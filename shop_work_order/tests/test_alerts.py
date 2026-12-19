# Part of the shop_work_order module. See work-orders-module-spec.md.
from datetime import datetime, timedelta

from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestAlerts(TransactionCase):

    def setUp(self):
        super().setUp()
        self.env.ref('shop_work_order.shop_hours_calendar').tz = 'UTC'  # decision D3
        self.env['shop.work.device'].search([]).active = False  # the suite also runs on a copy of a working shop
        self.partner = self.env['res.partner'].create({'name': 'Test customer', 'phone': '0551234567'})
        self.location = self.env.ref('shop_work_order.location_shelf_1')
        self.now = datetime(2026, 12, 20, 12, 0)  # inside shop hours
        self.Alerts = self.env['shop.work.alerts']

    def _keys(self, now=None):
        return [alert['key'] for alert in self.Alerts._compute(now or self.now)]

    def _order(self, **vals):
        values = {'partner_id': self.partner.id, 'pickup_datetime': datetime(2026, 12, 21, 12, 0)}
        values.update(vals)
        return self.env['shop.work.order'].create(values)

    def test_approval_risk_at_threshold(self):
        order = self._order(state='approval', pickup_datetime=self.now + timedelta(hours=4))
        self.assertIn('approval_risk', self._keys())
        order.pickup_datetime = self.now + timedelta(hours=5)
        self.assertNotIn('approval_risk', self._keys())

    def test_station_offline_after_5_minutes_in_shop_hours(self):
        device = self.env['shop.work.device'].create({
            'name': 'Printing laptop', 'last_seen': self.now - timedelta(minutes=6),
        })
        self.assertIn('station_offline', self._keys())
        device.last_seen = self.now - timedelta(minutes=2)
        self.assertNotIn('station_offline', self._keys())

    def test_station_audio_disabled(self):
        self.env['shop.work.device'].create({
            'name': 'Printing laptop', 'audio_ok': False, 'last_seen': self.now,
        })
        self.assertIn('station_audio', self._keys())

    def test_device_alerts_only_in_shop_hours(self):
        self.env['shop.work.device'].create({'name': 'Printing laptop', 'last_seen': None})
        self.assertNotIn('station_offline', self._keys(datetime(2026, 12, 20, 23, 0)))  # Sunday, after closing

    def test_not_picked_up_after_2_days(self):
        order = self._order(state='ready', location_id=self.location.id,
                            ready_at=self.now - timedelta(days=3))
        self.assertIn('not_picked_up', self._keys())
        order.ready_at = self.now - timedelta(days=1)
        self.assertNotIn('not_picked_up', self._keys())

    def test_delivery_never_gets_contact_or_not_picked_up(self):
        self._order(state='ready', is_delivery=True, location_id=self.location.id,
                    ready_at=self.now - timedelta(days=3),
                    delivery_datetime=self.now + timedelta(days=1))
        keys = self._keys()
        self.assertNotIn('contact_customer', keys)
        self.assertNotIn('not_picked_up', keys)

    def test_late_when_pickup_passed(self):
        self._order(state='design', pickup_datetime=self.now - timedelta(hours=1))
        self.assertIn('late', self._keys())

    def test_no_customer_excludes_samples(self):
        order = self._order(partner_id=False)
        sample = self._order(partner_id=False, is_sample=True)
        alerts = self.Alerts._compute(self.now)
        self.assertIn(order.id, [a.get('order_id') for a in alerts if a['key'] == 'no_customer'])
        self.assertNotIn(sample.id, [a.get('order_id') for a in alerts if a['key'] == 'no_customer'])

    def test_sorted_by_priority(self):
        self.env['shop.work.device'].create({'name': 'Printing laptop', 'last_seen': None})
        self._order(state='ready', location_id=False)
        priorities = [alert['priority'] for alert in self.Alerts._compute(self.now)]
        self.assertGreaterEqual(len(priorities), 2)
        self.assertEqual(priorities, sorted(priorities))
