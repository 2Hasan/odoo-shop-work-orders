# Part of the shop_work_order module. See work-orders-module-spec.md.
from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestConfigModels(TransactionCase):

    def test_default_stations(self):
        stations = self.env['shop.work.station'].search([('active', '=', True)])
        self.assertEqual(
            stations.mapped('name'),
            ['Printing', 'CO2 Laser', 'Fiber Marking', 'Gluing & Assembly'],
        )
        self.assertEqual(stations.mapped('beep_count'), [1, 2, 3, 4])
        self.assertEqual(stations.mapped('requires_file'), [True, True, True, False])

    def test_default_locations(self):
        names = self.env['shop.work.location'].search([]).mapped('name')
        self.assertTrue({'Shelf 1', 'Shelf 2', 'Large shelf'} <= set(names))

    def test_token_is_urlsafe_32_bytes(self):
        device = self.env['shop.work.device'].create({'name': 'Desk 1'})
        other = self.env['shop.work.device'].create({'name': 'Desk 2'})
        self.assertEqual(len(device.token), 43)  # 32 random bytes, URL-safe base64
        self.assertNotEqual(device.token, other.token)

    def test_new_token_changes_token(self):
        device = self.env['shop.work.device'].create({'name': 'Desk 1'})
        old_token = device.token
        device.action_new_token()
        self.assertNotEqual(device.token, old_token)

    def test_display_only_does_not_satisfy_station(self):
        station = self.env.ref('shop_work_order.station_printing')
        self.env['shop.work.device'].search([]).active = False  # the suite also runs on a copy of a working shop
        self.env['shop.work.device'].create({
            'name': 'Hall screen',
            'display_only': True,
            'station_ids': [(6, 0, station.ids)],
        })
        self.assertIn(station, self.env['shop.work.device']._warn_stations_without_device())
        self.env['shop.work.device'].create({
            'name': 'Printing laptop',
            'station_ids': [(6, 0, station.ids)],
        })
        self.assertNotIn(station, self.env['shop.work.device']._warn_stations_without_device())

    def test_beep_count_positive(self):
        station = self.env.ref('shop_work_order.station_printing')
        with self.assertRaises(ValidationError):
            station.beep_count = 0
