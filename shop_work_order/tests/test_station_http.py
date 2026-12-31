# Part of the shop_work_order module. See work-orders-module-spec.md.
import json
import re
import threading
from datetime import datetime, timedelta
from unittest import mock

from psycopg2.errorcodes import SERIALIZATION_FAILURE
from psycopg2.errors import SerializationFailure

from odoo import fields
from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tools import file_open

from .test_pos_tours import PosTourCommon


@tagged('post_install', '-at_install')
class TestStationHttp(HttpCase):

    def setUp(self):
        super().setUp()
        self.env.ref('shop_work_order.shop_hours_calendar').tz = 'UTC'  # decision D3
        self.env['res.lang']._activate_lang('ar_001')  # the Arabic page needs the language installed (spec 14)
        self.printing = self.env.ref('shop_work_order.station_printing')
        self.co2 = self.env.ref('shop_work_order.station_co2')
        self.gluing = self.env.ref('shop_work_order.station_gluing')
        Device = self.env['shop.work.device']
        self.printing_device = Device.create({'name': 'Printing laptop', 'station_ids': [(6, 0, self.printing.ids)]})
        self.co2_device = Device.create({'name': 'Laser laptop', 'station_ids': [(6, 0, self.co2.ids)]})
        self.gluing_device = Device.create({'name': 'Gluing laptop', 'station_ids': [(6, 0, self.gluing.ids)]})
        self.display = Device.create({
            'name': 'Hall screen', 'display_only': True, 'station_ids': [(6, 0, self.printing.ids)],
        })
        self.order, self.printing_step, self.co2_step, self.gluing_step = self._fixture()

    def _fixture(self):
        """Route [Printing ‖ CO2] -> [Gluing], sent to the workshop."""
        partner = self.env['res.partner'].create({'name': 'Test customer', 'phone': '0551234567'})
        order = self.env['shop.work.order'].create({
            'partner_id': partner.id,
            'pickup_datetime': datetime(2026, 12, 20, 12, 0),
            'file_path': 'Z:\\a.pdf',
        })
        item = self.env['shop.work.item'].create({'work_order_id': order.id, 'name': 'Sticker'})
        steps = self.env['shop.work.step'].create([
            {'item_id': item.id, 'station_id': self.printing.id, 'group': 1},
            {'item_id': item.id, 'station_id': self.co2.id, 'group': 1},
            {'item_id': item.id, 'station_id': self.gluing.id, 'group': 2},
        ])
        order.action_send_to_workshop()
        return order, steps[0], steps[1], steps[2]

    def _url(self, token, suffix=''):
        return '/work/station/%s%s' % (token, suffix)

    def _post(self, token, action, body):
        return self.url_open(
            self._url(token, '/' + action),
            data=json.dumps(body),
            headers={'Content-Type': 'application/json'},
        )

    # ----- pages and tokens (criteria 23, 25, 46) --------------------------

    def test_wrong_token_404(self):
        self.assertEqual(self.url_open(self._url('not-a-real-token')).status_code, 404)

    def test_inactive_device_404(self):
        self.printing_device.active = False
        self.assertEqual(self.url_open(self._url(self.printing_device.token)).status_code, 404)

    def test_page_rtl_for_ar(self):
        self.printing_device.lang = 'ar_001'
        response = self.url_open(self._url(self.printing_device.token))
        self.assertEqual(response.status_code, 200)
        self.assertIn('lang="ar_001"', response.text)
        self.assertIn('dir="rtl"', response.text)

    def test_page_names_its_icon(self):
        """Without an icon the browser asks for /favicon.ico, and Odoo builds a full 404 page for it."""
        page = self.url_open(self._url(self.printing_device.token)).text
        icon = re.search(r'<link rel="icon" href="([^"]+)"', page)
        self.assertTrue(icon)
        self.assertEqual(self.url_open(icon.group(1)).status_code, 200)

    def test_page_carries_its_own_style_and_script(self):
        """Odoo lists the modules' static folders once, when it starts. Where the module folder was added
        without a restart both files were missing, and the page was white with an empty button (owner,
        2026-12-17). In the page, they are also never an old copy kept by the browser."""
        page = self.url_open(self._url(self.printing_device.token)).text
        self.assertNotIn('/shop_work_order/static/', page)
        for name in ('station.css', 'station.js'):
            with file_open('shop_work_order/static/src/station/' + name) as handle:
                content = handle.read()
            self.assertIn(content, page)
            self.assertNotRegex(content, r'(?i)</(script|style)|<!--')  # it would end the element early

    def test_page_ltr_for_en(self):
        self.printing_device.lang = 'en_US'
        response = self.url_open(self._url(self.printing_device.token))
        self.assertIn('lang="en_US"', response.text)
        self.assertIn('dir="ltr"', response.text)

    def test_no_external_urls(self):
        """Criterion 25: the page references only this module's own files."""
        response = self.url_open(self._url(self.printing_device.token))
        self.assertNotIn('src="http', response.text)
        self.assertNotIn('href="http', response.text)

    # ----- data (criteria 34, 36) ------------------------------------------

    def test_data_has_counts_no_details_for_other_stations(self):
        response = self.url_open(self._url(self.printing_device.token, '/data'))
        payload = response.json()
        counts = {row['id']: row['ready_count'] for row in payload['stations']}
        self.assertEqual(counts[self.printing.id], 1)
        self.assertEqual(counts[self.co2.id], 1)
        self.assertEqual(counts[self.gluing.id], 0)
        own_ids = [card['id'] for card in payload['own_steps']]
        self.assertEqual(own_ids, [self.printing_step.id])
        self.assertNotIn(self.gluing_step.id, own_ids)
        self.assertNotIn('item', json.dumps([row for row in payload['stations'] if row['id'] == self.gluing.id]))

    def test_display_device_gets_counts_only(self):
        payload = self.url_open(self._url(self.display.token, '/data')).json()
        self.assertEqual(payload['own_steps'], [])
        self.assertTrue(payload['device']['display_only'])

    def test_every_station_counts_its_urgent_work(self):
        """The shop's request of 29/12/2026: also on the General Display, as a number like the others. Work that waits
        for another station is not counted yet, nor what is finished."""
        urgent, printing_step, co2_step, _gluing_step = self._fixture()
        urgent.urgent = True

        def counts(device):
            stations = self.url_open(self._url(device.token, '/data')).json()['stations']
            return {row['id']: (row['ready_count'], row['urgent_count']) for row in stations}

        expected = {self.printing.id: (2, 1), self.co2.id: (2, 1), self.gluing.id: (0, 0)}
        for device in (self.printing_device, self.display):
            self.assertEqual({key: value for key, value in counts(device).items() if key in expected}, expected)
        (printing_step | co2_step).action_done()
        self.assertEqual(counts(self.display)[self.printing.id], (1, 0))
        self.assertEqual(counts(self.display)[self.gluing.id], (1, 1))

    def test_every_screen_knows_what_to_sound(self):
        """The shop's request of 31/12/2026: every device sounds for every station, as with the beeps (spec 7.8), so the
        General Display too is told which steps are urgent and which the cashier alerts about. Only by their number."""
        urgent, printing_step, co2_step, _gluing_step = self._fixture()
        urgent.urgent = True
        called_at = datetime(2026, 12, 20, 9, 25)
        self.order.workshop_alert_at = called_at
        co2_step.state = 'problem'  # not ready any more, and somebody still has to come
        urgent.workshop_alert_at = called_at + timedelta(minutes=5)

        def key(step, moment):
            return '%d-%d' % (step.id, (moment - datetime(1970, 1, 1)).total_seconds())

        for device in (self.gluing_device, self.display):
            with self.subTest(device=device.name):
                stations = {row['id']: row for row in self._data(device)['stations']}
                printing, co2, gluing = (stations[s.id] for s in (self.printing, self.co2, self.gluing))
                self.assertEqual(printing['urgent_step_ids'], printing_step.ids)
                self.assertEqual((co2['urgent_step_ids'], gluing['urgent_step_ids']), ([], []))
                self.assertCountEqual(co2['alert_keys'], [
                    key(self.co2_step, called_at), key(co2_step, called_at + timedelta(minutes=5))])
                self.assertEqual([row['alert_count'] for row in (printing, co2, gluing)], [2, 2, 0])
                self.assertEqual(gluing['alert_keys'], [])  # it waits for the others

    def test_display_device_only_ping(self):
        """Criterion 36: any action except ping is refused on a General Display."""
        self.assertEqual(self._post(self.display.token, 'done', {'step_id': self.printing_step.id}).status_code, 403)
        self.assertEqual(self._post(self.display.token, 'ping', {'audio_ok': False}).status_code, 200)
        self.assertFalse(self.display.audio_ok)

    # ----- actions (criterion 23, station ownership) -----------------------

    def test_other_station_step_is_403(self):
        """Criterion 23: a device cannot change steps of another station."""
        response = self._post(self.printing_device.token, 'done', {'step_id': self.gluing_step.id})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.gluing_step.state, 'waiting')

    def test_done_over_http_opens_next_group(self):
        self._post(self.printing_device.token, 'done', {'step_id': self.printing_step.id})
        self._post(self.co2_device.token, 'done', {'step_id': self.co2_step.id})
        self.assertEqual(self.gluing_step.state, 'ready')

    def test_parallel_done_over_http_opens_gluing_once(self):
        """Criterion 19 over HTTP: two devices send Done at the same time; Gluing opens once."""
        results = []

        def send(token, step):
            results.append(self._post(token, 'done', {'step_id': step.id}).status_code)

        threads = [
            threading.Thread(target=send, args=(self.printing_device.token, self.printing_step)),
            threading.Thread(target=send, args=(self.co2_device.token, self.co2_step)),
        ]
        # Each request first saves what the test changed, on the test's one cursor. Save it now: two threads
        # saving at once on that cursor broke a request (psycopg2 "no results to fetch"), not the server.
        self.env.flush_all()
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(results, [200, 200])
        self.env.invalidate_all()
        self.assertEqual(self.gluing_step.state, 'ready')
        opened_at = self.gluing_step.ready_at
        self._post(self.printing_device.token, 'done', {'step_id': self.printing_step.id})
        self.env.invalidate_all()
        self.assertEqual(self.gluing_step.ready_at, opened_at)

    def test_done_is_run_again_after_a_conflict(self):
        """Two laptops finish at the same moment: PostgreSQL refuses one of them and Odoo runs that request
        again. The step must still be named in it, so the body is kept (the check of 24/12/2026)."""
        Step = type(self.printing_step)
        action_done = Step.action_done
        tries = []

        def refused_once(step, device=None):
            tries.append(step.id)
            if len(tries) == 1:
                error = SerializationFailure()
                error.__setstate__({'pgcode': SERIALIZATION_FAILURE})
                raise error
            return action_done(step, device=device)

        with mock.patch.object(Step, 'action_done', refused_once), \
                mock.patch('odoo.service.model.time.sleep'):  # it waits up to two seconds before the second try
            response = self._post(self.printing_device.token, 'done', {'step_id': self.printing_step.id})
        self.assertEqual((response.status_code, len(tries)), (200, 2))
        self.env.invalidate_all()
        self.assertEqual(self.printing_step.state, 'done')

    def test_undo_over_http_within_60s(self):
        t0 = datetime(2026, 12, 20, 9, 0)
        with mock.patch.object(fields.Datetime, 'now', return_value=t0):
            self._post(self.printing_device.token, 'done', {'step_id': self.printing_step.id})
        with mock.patch.object(fields.Datetime, 'now', return_value=t0 + timedelta(seconds=30)):
            response = self._post(self.printing_device.token, 'undo', {'step_id': self.printing_step.id})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.printing_step.state, 'ready')

    def test_undo_over_http_refused_after_60s(self):
        """Criterion 20 over HTTP."""
        t0 = datetime(2026, 12, 20, 9, 0)
        with mock.patch.object(fields.Datetime, 'now', return_value=t0):
            self._post(self.printing_device.token, 'done', {'step_id': self.printing_step.id})
        with mock.patch.object(fields.Datetime, 'now', return_value=t0 + timedelta(seconds=61)):
            response = self._post(self.printing_device.token, 'undo', {'step_id': self.printing_step.id})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.printing_step.state, 'done')

    # ----- last_seen (spec 10.8) ------------------------------------------

    def test_last_seen_written_at_most_once_per_minute(self):
        t0 = datetime(2026, 12, 20, 9, 0)
        with mock.patch.object(fields.Datetime, 'now', return_value=t0):
            self.url_open(self._url(self.printing_device.token, '/data'))
        first = self.printing_device.last_seen
        self.assertTrue(first)
        with mock.patch.object(fields.Datetime, 'now', return_value=t0 + timedelta(seconds=30)):
            self.url_open(self._url(self.printing_device.token, '/data'))
        self.env.invalidate_all()
        self.assertEqual(self.printing_device.last_seen, first)

    # ----- what each screen shows (spec 7.8) -------------------------------

    def _data(self, device):
        return self.url_open(self._url(device.token, '/data')).json()

    def test_finished_step_is_offered_for_undo_for_60s(self):
        """Criterion 20: the page can offer Undo only if the server lists the finished step."""
        t0 = datetime(2026, 12, 20, 9, 0)
        with mock.patch.object(fields.Datetime, 'now', return_value=t0):
            self._post(self.printing_device.token, 'done', {'step_id': self.printing_step.id})
            payload = self._data(self.printing_device)
        self.assertEqual([step['id'] for step in payload['undo_steps']], [self.printing_step.id])
        self.assertEqual(payload['own_steps'], [])
        with mock.patch.object(fields.Datetime, 'now', return_value=t0 + timedelta(seconds=61)):
            self.assertEqual(self._data(self.printing_device)['undo_steps'], [])

    def test_no_undo_for_what_the_customer_has_taken(self):
        """The check of 24/12/2026: a sticker handed over a moment after Done went back to the station."""
        item = self.env['shop.work.item'].create({'work_order_id': self.order.id, 'name': 'Handed over'})
        step = self.env['shop.work.step'].create({'item_id': item.id, 'station_id': self.gluing.id, 'state': 'ready'})
        self._post(self.gluing_device.token, 'done', {'step_id': step.id})
        self.assertEqual([row['id'] for row in self._data(self.gluing_device)['undo_steps']], [step.id])
        self.env.invalidate_all()
        self.order.action_partial_pickup(item.ids)
        self.assertEqual(self._data(self.gluing_device)['undo_steps'], [])

    def test_returned_order_leaves_every_screen(self):
        """Criterion 22: paused steps are in no list and in no count."""
        self.order.action_return_to_design()
        payload = self._data(self.gluing_device)
        self.assertEqual(payload['own_steps'], [])
        self.assertEqual([row['ready_count'] for row in payload['stations']], [0] * len(payload['stations']))

    def test_unsent_order_is_on_no_screen(self):
        order = self.env['shop.work.order'].create({
            'partner_id': self.order.partner_id.id, 'pickup_datetime': datetime(2026, 12, 20, 12, 0)})
        item = self.env['shop.work.item'].create({'work_order_id': order.id, 'name': 'Not sent'})
        step = self.env['shop.work.step'].create({'item_id': item.id, 'station_id': self.gluing.id, 'group': 1})
        self.assertNotIn(step.id, [card['id'] for card in self._data(self.gluing_device)['own_steps']])

    def test_card_next_and_file_come_from_its_route(self):
        """Route 1 Printing -> Gluing, route 2 CO2 with its own file: each card speaks of its own route."""
        order = self.env['shop.work.order'].create({
            'partner_id': self.order.partner_id.id,
            'pickup_datetime': datetime(2026, 12, 20, 12, 0),
            'file_path': 'Z:\\a.pdf',
        })
        item = self.env['shop.work.item'].create({'work_order_id': order.id, 'name': 'Sign'})
        printing, _gluing, co2 = self.env['shop.work.step'].create([
            {'item_id': item.id, 'station_id': self.printing.id, 'group': 1},
            {'item_id': item.id, 'station_id': self.gluing.id, 'group': 2},
            {'item_id': item.id, 'station_id': self.co2.id, 'group': 1, 'route': 2, 'file_path': 'Z:\\cut.dxf'},
        ])
        order.action_send_to_workshop()

        def card(device, step):
            payload = self.url_open(self._url(device.token, '/data')).json()
            return next(row for row in payload['own_steps'] if row['id'] == step.id)

        laser = card(self.co2_device, co2)
        self.assertEqual((laser['next'], laser['file_path']), ([], 'Z:\\cut.dxf'))
        printed = card(self.printing_device, printing)
        self.assertEqual((printed['next'], printed['file_path']), ([self.gluing.name], 'Z:\\a.pdf'))

    def test_station_shows_the_preview_of_its_step(self):
        """The shop's request of 19/12/2026: a picture of the design beside the path, for this station only."""
        png = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=='

        def card(device, step):
            return next(row for row in self._data(device)['own_steps'] if row['id'] == step.id)

        def image(device, step, size=''):
            return self.url_open(self._url(device.token, '/image/%d%s' % (step.id, size)))

        self.assertFalse(card(self.printing_device, self.printing_step)['image'])
        self.assertEqual(image(self.printing_device, self.printing_step).status_code, 404)
        self.printing_step.preview_image = png
        self.assertTrue(card(self.printing_device, self.printing_step)['image'])
        for size in ('', '?size=full'):
            response = image(self.printing_device, self.printing_step, size)
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.headers['Content-Type'].startswith('image/'))
        # Another station's device and the General Display get nothing.
        self.assertEqual(image(self.co2_device, self.printing_step).status_code, 404)
        self.assertEqual(image(self.display, self.printing_step).status_code, 404)
        # A step without its own picture shows the item's.
        self.assertFalse(card(self.co2_device, self.co2_step)['image'])
        self.co2_step.item_id.preview_image = png
        self.assertTrue(card(self.co2_device, self.co2_step)['image'])
        self.assertEqual(image(self.co2_device, self.co2_step).status_code, 200)

    def test_the_workshop_is_not_told_the_customer(self):
        """The shop's request of 31/12/2026: most customers are named by their number, so the name is left out too, and
        not only on the page: it is not sent."""
        self.order.partner_id.name = '+973 3900 1122'
        for device in (self.printing_device, self.gluing_device, self.display):
            with self.subTest(device=device.name):
                answer = self.url_open(self._url(device.token, '/data')).text
                self.assertNotIn('3900 1122', answer)
                self.assertNotIn('0551234567', answer)
        self.assertIn(self.order.name, self.url_open(self._url(self.printing_device.token, '/data')).text)

    def test_pickup_is_shown_in_shop_time(self):
        self.env.ref('shop_work_order.shop_hours_calendar').tz = 'Asia/Bahrain'  # UTC+3
        card = self._data(self.printing_device)['own_steps'][0]
        self.assertEqual(card['pickup_text'], '20/12 3:00 PM')  # 12-hour clock (the shop's request, 19/12/2026)
        self.printing_device.lang = 'ar_001'
        card = self._data(self.printing_device)['own_steps'][0]
        self.assertEqual(card['pickup_text'], '20/12 3:00 م')

    def test_waiting_step_cannot_be_reported_as_a_problem(self):
        response = self._post(self.gluing_device.token, 'problem', {'step_id': self.gluing_step.id, 'reason': 'x'})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.gluing_step.state, 'waiting')

    def test_the_worker_says_what_the_problem_is(self):
        """The shop's request of 28/12/2026: under "Other" the worker writes it. Kept as written, at most 500
        letters, without the blanks around it."""
        for sent, kept in (
            (' The ink is finished\nonly black is left \n', 'The ink is finished\nonly black is left'),
            ('x' * 600, 'x' * 500),
            (' \n ', False),
            (None, False),
            ({'not': 'words'}, False),
        ):
            with self.subTest(sent=str(sent)[:30]):
                self.printing_step.action_retry()
                response = self._post(
                    self.printing_device.token, 'problem', {'step_id': self.printing_step.id, 'reason': sent})
                self.assertEqual(response.status_code, 200)
                self.env.invalidate_all()
                self.assertEqual((self.printing_step.state, self.printing_step.problem_reason or False),
                                 ('problem', kept))

    def test_malformed_step_id_is_403(self):
        self.assertEqual(self._post(self.printing_device.token, 'done', {'step_id': 'abc'}).status_code, 403)

    def test_display_fills_the_screen(self):
        """Decision D14: the numbers on the General Display are read from across the room."""
        self.browser_js(self._url(self.display.token), """
            const bar = document.querySelector('.wo-stations').getBoundingClientRect();
            const size = parseFloat(getComputedStyle(document.querySelector('.wo-station-count')).fontSize);
            const ok = bar.height >= window.innerHeight - 1 && size >= window.innerHeight / 5;
            console[ok ? 'log' : 'error'](ok ? 'test successful' : 'height ' + bar.height + ', number ' + size);
        """, ready="!!document.querySelector('.wo-station-count')", login=None, timeout=90)

    def test_display_names_the_urgent_work(self):
        """The shop's request of 29/12/2026: read from across the room as well, and the stations stay on the screen, also
        when there is urgent work in both rows."""
        urgent, printing_step, co2_step, _gluing_step = self._fixture()
        (self.order | urgent).urgent = True
        (self.order | urgent).workshop_alert_at = fields.Datetime.now()  # the shop's request of 31/12/2026
        (printing_step | co2_step).action_done()
        self.browser_js(self._url(self.display.token), """
            const check = (what, ok) => { if (!ok) { throw new Error('wrong: ' + what); } };
            for (const [name, words] of [['urgent', 'Urgent: 1'], ['call', 'Alert: 1']]) {
                const mark = document.querySelector('[data-station="%s"] .wo-station-' + name);
                check('the words ' + words, mark && mark.textContent === words);
                check('only where there is some', document.querySelectorAll('.wo-station-' + name).length === 3);
                check('large', parseFloat(getComputedStyle(mark).fontSize) >= window.innerHeight / 20);
            }
            const height = document.querySelector('.wo-stations').getBoundingClientRect().height;
            check('the stations fit on the screen: ' + height, height <= window.innerHeight + 1);
            console.log('test successful');
        """ % self.printing.id, ready="!!document.querySelector('.wo-station-count')", login=None, timeout=90)

    def test_urgent_order_stands_out(self):
        """The shop's request of 29/12/2026: a small yellow word beside the number was not seen. A red band is across
        the whole card, on the station's number above it, and beside the job that is still coming."""
        urgent, _printing_step, _co2_step, _gluing_step = self._fixture()
        urgent.write({'urgent': True, 'pickup_datetime': datetime(2026, 12, 27, 12, 0)})
        self.printing_device.station_ids |= self.gluing
        self.browser_js(self._url(self.printing_device.token), """
            const all = (selector, root = document) => [...root.querySelectorAll(selector)];
            const check = (what, ok) => { if (!ok) { throw new Error('wrong: ' + what); } };
            const [urgent, other] = all('.wo-card');
            check('the urgent one is first', urgent.querySelector('.wo-number').textContent === '%s');
            check('the other has no band', all('.wo-urgent-band', other).length === 0);
            const band = urgent.querySelector('.wo-urgent-band');
            check('the band says it', band && band.textContent === 'Urgent');
            const [outer, inner] = [urgent, band].map((node) => node.getBoundingClientRect());
            check('across the card: ' + inner.width + ' of ' + outer.width, inner.width >= outer.width - 1);
            check('above everything on the card', inner.top - outer.top <= 1);
            const style = getComputedStyle(band);
            check('white on red', style.backgroundColor === 'rgb(213, 0, 0)' && style.color === 'rgb(255, 255, 255)');
            check('large: ' + style.fontSize, parseFloat(style.fontSize) >= 26);
            check('two jobs fit on a laptop screen, not ' + outer.height + ' pixels each', outer.height < 290);
            const tile = (id) => document.querySelector('[data-station="' + id + '"] .wo-station-urgent');
            check('the number of the station', tile(%d).textContent === 'Urgent: 1');
            check('no number for work that waits', !tile(%d));
            const coming = document.querySelector('.wo-coming summary');
            const inside = coming.querySelector('.wo-urgent-mark');
            check('said while the list is folded: ' + coming.textContent, inside && inside.textContent === 'Urgent: 1');
            coming.click();
            const rows = all('.wo-waiting').map((row) => all('.wo-urgent-mark', row).map((mark) => mark.textContent).join());
            check('the job that is coming is marked and first: ' + rows, JSON.stringify(rows) === '["Urgent",""]');
            console.log('test successful');
        """ % (urgent.name, self.printing.id, self.gluing.id),
            ready="document.querySelectorAll('.wo-card').length === 2", login=None, timeout=90)

    def test_the_order_of_the_cashiers_alert_stands_out(self):
        """The shop's request of 31/12/2026: the cashier alerts the workshop about one order. It has a colour of its own,
        not the red of the urgent ones, and is before them."""
        urgent, both = self._fixture()[0], self._fixture()[0]
        (urgent | both).urgent = True
        both.pickup_datetime = datetime(2026, 12, 27, 12, 0)
        (self.order | both).action_alert_workshop()
        self.printing_device.station_ids |= self.gluing
        self.browser_js(self._url(self.printing_device.token), """
            const all = (selector, root = document) => [...root.querySelectorAll(selector)];
            const check = (what, ok) => { if (!ok) { throw new Error('wrong: ' + what); } };
            const VIOLET = 'rgb(106, 27, 154)';
            const [both, called, urgent] = all('.wo-card');
            const names = all('.wo-card .wo-number').map((node) => node.textContent).join();
            check('the order of the cards: ' + names, names === '%s');
            for (const card of [both, called]) {
                const band = card.querySelector('.wo-call-band');
                check('the band says who and when: ' + (band && band.textContent),
                      band && /^Alert from the cashier · \\d{1,2}:\\d\\d (AM|PM)$/.test(band.textContent));
                const style = getComputedStyle(band);
                check('white on violet', style.backgroundColor === VIOLET && style.color === 'rgb(255, 255, 255)');
                check('large: ' + style.fontSize, parseFloat(style.fontSize) >= 26);
                check('a frame of the same colour', getComputedStyle(card).boxShadow.includes(VIOLET));
                const bands = all('.wo-call-band, .wo-urgent-band', card).map((node) => node.getBoundingClientRect());
                const box = card.getBoundingClientRect();
                const width = bands.reduce((total, band) => total + band.width, 0);
                check('across the card: ' + width + ' of ' + box.width, width >= box.width - 1);
                check('above everything on the card, in one line', bands.every((band) => band.top - box.top <= 1));
                check('two jobs fit on a laptop screen, not ' + box.height + ' pixels each', box.height < 290);
            }
            check('red too, for the urgent one', all('.wo-urgent-band', both).length === 1
                && getComputedStyle(both).boxShadow.includes('rgb(213, 0, 0)'));
            check('nothing violet on the others', !urgent.querySelector('.wo-call-band'));
            const tile = (id) => document.querySelector('[data-station="' + id + '"] .wo-station-call');
            check('the number of the station', tile(%d).textContent === 'Alert: 2');
            check('no number for work that waits', !tile(%d));
            const coming = document.querySelector('.wo-coming summary');
            check('said while the list is folded', coming.querySelector('.wo-call-mark').textContent === 'Alert: 2');
            coming.click();
            const rows = all('.wo-waiting').map((row) => all('.wo-call-mark, .wo-urgent-mark', row).map((mark) => mark.textContent).join());
            check('the jobs that are coming: ' + rows, JSON.stringify(rows) === '["Alert,Urgent","Alert","Urgent"]');
            console.log('test successful');
        """ % (','.join((both | self.order | urgent).mapped('name')), self.printing.id, self.gluing.id),
            ready="document.querySelectorAll('.wo-card').length === 3", login=None, timeout=90)

    def test_sounds_in_a_browser(self):
        """The shop's request of 31/12/2026: urgent work has an alarm and the cashier's alert a sound of its own. They come
        at once, also when the station has just beeped; then its beeps say which station it is. Other new work only beeps."""
        cashier = new_test_user(self.env, 'sounds_cashier', groups='point_of_sale.group_pos_user')
        self.env['ir.config_parameter'].sudo().set_param('shop_work_order.beep_interval_seconds', '60')
        self.gluing.beep_count = 2
        urgent, printing_step, co2_step, _gluing_step = self._fixture()
        urgent.urgent = True
        self.printing_device.station_ids |= self.co2 | self.gluing
        self.browser_js(self._url(self.printing_device.token), """
            const until = (what, find, limit = 20000) => new Promise((resolve, reject) => {
                const end = performance.now() + limit;
                (function poll() {
                    const found = find();
                    if (found) { resolve(found); }
                    else if (performance.now() > end) { reject(new Error('never happened: ' + what)); }
                    else { setTimeout(poll, 50); }
                })();
            });
            const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
            // A loudspeaker that writes down what it plays: the pitches of each tone, its start and its end.
            const tones = [];
            const seconds = () => performance.now() / 1000;
            const param = (values) => ({
                set value(value) { values.push(value); },
                setValueAtTime(value) { values.push(value); },
                linearRampToValueAtTime(value) { values.push(value); },
            });
            window.AudioContext = class {
                constructor() { this.state = 'suspended'; }
                get currentTime() { return seconds(); }
                resume() { this.state = 'running'; return Promise.resolve(); }
                createGain() { return { gain: param([]), connect() {} }; }
                createOscillator() {
                    const tone = { pitches: [], start: 0, end: 0 };
                    return {
                        frequency: param(tone.pitches),
                        connect() {},
                        start(at = seconds()) { tone.start = at; tones.push(tone); },
                        stop(at) { tone.end = at; },
                    };
                }
            };
            // The alarm rises and falls, a beep is one short tone of 880 Hz, and the rest is the cashier's sound.
            const kind = ({ pitches }) => Math.max(...pitches) - Math.min(...pitches) > 300 ? 'alarm'
                : pitches[0] === 880 ? 'beep' : 'call';
            const heard = () => {
                const kinds = tones.map(kind);
                return kinds.filter((name, i) => name === 'beep' || name !== kinds[i - 1]).join(' ');
            };
            const hear = async (what, expected) => {
                await until(what + ': ' + expected, () => heard().length >= expected.length).catch((error) => {
                    throw new Error(error.message + ', heard: ' + heard());
                });
                await pause(1500);  // nothing comes after it
                if (heard() !== expected) { throw new Error(what + ', heard: ' + heard()); }
                const length = (name) => tones.filter((tone) => kind(tone) === name)
                    .reduce((total, tone) => total + tone.end - tone.start, 0);
                if (expected.includes('alarm') && length('alarm') < 1.5) { throw new Error('the alarm is short: ' + length('alarm')); }
                const late = tones.find((tone, i) => i && tone.start < tones[i - 1].end - 0.002);
                if (late) { throw new Error(what + ', two sounds at the same time: ' + JSON.stringify(tones)); }
                tones.length = 0;
            };
            const finish = async (...steps) => {
                for (const step of steps) {
                    await pause(600);  // a second tap at once is one tap
                    document.querySelector('[data-step="' + step + '"] .wo-done').click();
                    await until('step ' + step + ' is finished', () => !document.querySelector('[data-step="' + step + '"]'));
                }
            };
            const till = async (...args) => {
                const answer = await fetch('/web/dataset/call_kw/shop.work.pos/wo_pos_action', {
                    method: 'POST', headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ jsonrpc: '2.0', method: 'call', params: {
                        model: 'shop.work.pos', method: 'wo_pos_action', args, kwargs: {} } }),
                }).then((response) => response.json());
                if (answer.error) { throw new Error(JSON.stringify(answer.error)); }
            };
            const [normal, printed, cut, urgentPrinted, urgentCut] = %s;
            (async () => {
                document.querySelector('#wo-start-btn').click();
                await until('the sound is on', () => document.querySelector('#wo-banner-sound').hidden);
                await finish(printed, cut);
                await hear('new work for gluing', 'beep beep');
                await finish(urgentPrinted, urgentCut);
                await hear('urgent work for gluing', 'alarm beep beep');
                await till(normal, 'alert_workshop');
                await hear('the cashier alerts about the first one', 'call beep beep');
                await till(normal, 'alert_workshop');
                await till(normal, 'set_urgent', { urgent: true });
                await hear('alerted again, and marked urgent', 'alarm call beep beep');
                console.log('test successful');
            })().catch((error) => console.error(error.message));
        """ % json.dumps([self.order.id, self.printing_step.id, self.co2_step.id, printing_step.id, co2_step.id]),
            ready="document.querySelectorAll('.wo-card').length === 4", login=cashier.login, timeout=150)

    def test_the_card_has_only_what_the_work_needs(self):
        """The shop's request of 31/12/2026. The version is on the card when there is an older paper of the same order: the
        worker compares the two."""
        self._fixture()
        self.order.action_return_to_design()
        self.order.action_send_to_workshop()
        self.browser_js(self._url(self.printing_device.token), """
            const check = (what, ok) => { if (!ok) { throw new Error('wrong: ' + what); } };
            const versions = [...document.querySelectorAll('.wo-card')].map((card) => {
                const version = card.querySelector('.wo-version');
                return card.querySelector('.wo-number').textContent + (version ? ' ' + version.textContent : '');
            });
            check('the versions: ' + versions, versions.includes('%s Ticket version 2')
                && versions.filter((version) => version.includes('version')).length === 1);
            check('no other station of the same moment', !document.body.innerText.includes('In parallel with'));
            check('where it goes next', document.querySelector('.wo-details').textContent.includes('Next: '));
            console.log('test successful');
        """ % self.order.name, ready="document.querySelectorAll('.wo-card').length === 2", login=None, timeout=90)

    def test_a_double_tap_is_one_tap(self):
        """The check of 24/12/2026: the second tap on Undo showed an error, though the first had worked."""
        self.browser_js(self._url(self.printing_device.token), """
            const until = (what, find) => new Promise((resolve, reject) => {
                const end = Date.now() + 15000;
                (function poll() {
                    const found = find();
                    if (found) { resolve(found); }
                    else if (Date.now() > end) { reject(new Error('never happened: ' + what)); }
                    else { setTimeout(poll, 50); }
                })();
            });
            const one = (selector) => document.querySelector(selector);
            (async () => {
                one('#wo-start-btn').click();
                one('.wo-done').click();
                one('.wo-done').click();
                const undo = await until('undo offered', () => one('.wo-undo'));
                const sent = [];
                const send = window.fetch;
                window.fetch = (url, options) => {
                    if (options && options.method === 'POST') { sent.push(url); }
                    return send(url, options);
                };
                undo.click();
                undo.click();
                await until('card is back', () => one('.wo-done') && !one('.wo-undo'));
                await new Promise((resolve) => setTimeout(resolve, 1500));
                const banner = one('#wo-banner-connection');
                if (!banner.hidden) { throw new Error('an error is shown: ' + banner.textContent); }
                if (sent.length !== 1) { throw new Error('sent ' + sent.length + ' times'); }
                one('.wo-done').click();  // the next tap works
                await until('undo offered again', () => one('.wo-undo'));
                console.log('test successful');
            })().catch((error) => console.error(error.message));
        """, ready="!!document.querySelector('.wo-card')", login=None, timeout=90)

    def test_a_double_tap_finishes_one_order(self):
        """The check of 24/12/2026: after the first tap the cards move up, and the second tap of a fast hand
        landed on the next order."""
        self._fixture()
        self.browser_js(self._url(self.printing_device.token), """
            const until = (what, find) => new Promise((resolve, reject) => {
                const end = performance.now() + 15000;
                (function poll() {
                    if (find()) { resolve(); }
                    else if (performance.now() > end) { reject(new Error('never happened: ' + what)); }
                    else { setTimeout(poll, 50); }
                })();
            });
            const cards = () => document.querySelectorAll('.wo-done').length;
            const tapDone = () => document.querySelector('.wo-done').click();
            (async () => {
                document.querySelector('#wo-start-btn').click();
                if (cards() !== 2) { throw new Error('two orders expected, found ' + cards()); }
                const now = Date.now();
                Date.now = () => now;  // the second tap comes at once, however slow this computer is
                tapDone();
                await until('the first order is finished', () => cards() === 1);
                tapDone();
                await new Promise((resolve) => setTimeout(resolve, 1500));
                if (cards() !== 1) { throw new Error('the next order was finished too'); }
                Date.now = () => now + 1000;
                tapDone();
                await until('the next order is finished', () => cards() === 0);
                console.log('test successful');
            })().catch((error) => console.error(error.message));
        """, ready="document.querySelectorAll('.wo-card').length === 2", login=None, timeout=90)

    def test_picture_opens_on_the_whole_screen(self):
        """The shop's request of 19/12/2026: a tap on the picture shows it on the whole screen, it stays open
        through a refresh of the cards, and another tap closes it."""
        self.printing_step.preview_image = (
            'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==')
        self.browser_js(self._url(self.printing_device.token), """
            const until = (what, find) => new Promise((resolve, reject) => {
                const end = Date.now() + 15000;
                (function poll() {
                    const found = find();
                    if (found) { resolve(found); }
                    else if (Date.now() > end) { reject(new Error('never happened: ' + what)); }
                    else { setTimeout(poll, 50); }
                })();
            });
            const one = (selector) => document.querySelector(selector);
            const check = (what, ok) => { if (!ok) { throw new Error('wrong: ' + what); } };
            (async () => {
                one('#wo-start-btn').click();
                const thumb = await until('a picture beside the path', () => one('.wo-thumb img'));
                await until('the small picture is loaded', () => thumb.complete && thumb.naturalWidth > 0);
                one('.wo-thumb').click();
                const big = await until('the picture on the whole screen', () => one('#wo-zoom img'));
                await until('the big picture is loaded', () => big.complete && big.naturalWidth > 0);
                const card = one('.wo-card');
                await until('the page refreshed', () => one('.wo-card') && one('.wo-card') !== card);
                check('still open after the refresh', one('#wo-zoom'));
                one('#wo-zoom').click();
                check('closed by a tap', !one('#wo-zoom'));
                console.log('test successful');
            })().catch((error) => console.error(error.message));
        """, ready="!!document.querySelector('.wo-card')", login=None, timeout=90)

    def test_arabic_page_in_a_browser(self):
        """Criteria 20, 22, 45 and 46: Done, Undo, an open menu across a refresh, Arabic text, Latin digits."""
        self.order.note = 'Blue vinyl'
        self.order.action_alert_workshop()
        self.env.ref('base.module_shop_work_order')._update_translations(['ar_001'])
        self.printing_device.lang = 'ar_001'
        self.browser_js(self._url(self.printing_device.token), """
            const until = (what, find) => new Promise((resolve, reject) => {
                const end = Date.now() + 15000;
                (function poll() {
                    const found = find();
                    if (found) { resolve(found); }
                    else if (Date.now() > end) { reject(new Error('never happened: ' + what)); }
                    else { setTimeout(poll, 50); }
                })();
            });
            const one = (selector) => document.querySelector(selector);
            const check = (what, ok) => { if (!ok) { throw new Error('wrong: ' + what); } };
            (async () => {
                one('#wo-start-btn').click();
                check('direction', document.documentElement.dir === 'rtl');
                check('station name', one('.wo-station-name').textContent === 'الطباعة');
                check('Latin digits', !/[٠-٩]/.test(document.body.innerText));
                const band = one('.wo-call-band').textContent;
                check('the alert of the cashier: ' + band, /^تنبيه من الكاشير · \\d{1,2}:\\d\\d [صم]$/.test(band));
                check('the note has a label', one('.wo-note').textContent === 'ملاحظة: Blue vinyl');
                check('the time left is in words', /(خلال|قبل) /.test(one('.wo-pickup').textContent));
                const height = one('.wo-card').getBoundingClientRect().height;
                check('two jobs fit on a laptop screen, not ' + height + ' pixels each', height < 290);
                one('.wo-done').click();
                (await until('undo offered', () => one('.wo-undo'))).click();
                await until('card is back', () => one('.wo-done') && !one('.wo-undo'));
                one('.wo-problem-menu summary').click();
                const card = one('.wo-card');
                await until('the page refreshed', () => one('.wo-card') && one('.wo-card') !== card);
                check('menu still open', one('.wo-problem-menu').open);
                console.log('test successful');
            })().catch((error) => console.error(error.message));
        """, ready="!!document.querySelector('.wo-card')", login=None, timeout=90)

    def test_other_problem_in_a_browser(self):
        """The shop's request of 28/12/2026: "Other" opens a place to write what the problem is. What is typed stays
        while the cards are drawn again, and when it could not be sent. Without a word it is "Other", as before."""
        self._fixture()
        self.browser_js(self._url(self.printing_device.token), """
            const until = (what, find) => new Promise((resolve, reject) => {
                const end = Date.now() + 15000;
                (function poll() {
                    const found = find();
                    if (found) { resolve(found); }
                    else if (Date.now() > end) { reject(new Error('never happened: ' + what)); }
                    else { setTimeout(poll, 50); }
                })();
            });
            const all = (selector) => [...document.querySelectorAll(selector)];
            const one = (selector) => document.querySelector(selector);
            const check = (what, ok) => { if (!ok) { throw new Error('wrong: ' + what); } };
            const press = (key) => document.activeElement.dispatchEvent(
                new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true }));
            const button = (label) => all('#wo-ask button').find((node) => node.textContent === label);
            const open = async () => {
                const menu = one('.wo-problem-menu');
                if (!menu.open) { menu.querySelector('summary').click(); }
                all('.wo-reason').find((node) => node.textContent === 'Other').click();
                return until('a place to write', () => one('#wo-ask textarea'));
            };
            (async () => {
                one('#wo-start-btn').click();
                let field = await open();
                check('the cursor is in it', document.activeElement === field);
                const number = one('.wo-card .wo-number').textContent;
                check('it names the job', one('#wo-ask').textContent.includes(number + ' · Sticker'));
                check('nothing is sent yet', all('.wo-problem').length === 0);
                check('as long as the server keeps', field.maxLength === 500);
                field.value = 'The ink is finished';
                const card = one('.wo-card');
                await until('the page refreshed', () => one('.wo-card') && one('.wo-card') !== card);
                check('what is typed stays', one('#wo-ask textarea').value === 'The ink is finished');
                check('and the cursor too', document.activeElement === field);
                press('Escape');
                check('closed with Escape', !one('#wo-ask'));
                field = await open();
                button('Cancel').click();
                check('closed with Cancel, nothing sent', !one('#wo-ask') && !one('.wo-problem'));
                // The connection drops: the words stay, with the message, and are sent again.
                field = await open();
                field.value = ' The ink is finished\\nonly black ';
                const send = window.fetch;
                window.fetch = () => Promise.reject(new TypeError('Failed to fetch'));
                button('Send').click();
                await until('the message', () => one('#wo-ask').textContent.includes('Connection lost'));
                check('the words are still there', field.value.includes('only black'));
                window.fetch = send;
                field.focus();
                press('Enter');
                press('Enter');  // twice is once
                const problem = await until('the card says it', () => one('.wo-problem'));
                check('in its own lines', problem.innerText === 'The ink is finished\\nonly black');
                check('closed after it was sent', !one('#wo-ask'));
                // The next job, without a word.
                await open();
                button('Send').click();
                await until('the second problem', () => all('.wo-problem').length === 2);
                check('it says Other', all('.wo-problem').some((node) => node.textContent === 'Other'));
                console.log('test successful');
            })().catch((error) => console.error(error.message));
        """, ready="document.querySelectorAll('.wo-card').length === 2", login=None, timeout=90)


@tagged('post_install', '-at_install')
class TestStationSoldItem(PosTourCommon):
    """The station page of a product sold at the till."""

    def test_the_customer_note_in_a_browser(self):
        """The shop's request of 28/12/2026: the size and the colour are on the card, each line in its place."""
        printing = self.env.ref('shop_work_order.station_printing')
        device = self.env['shop.work.device'].create({'name': 'Printing laptop', 'station_ids': [(6, 0, printing.ids)]})
        sale = self.env['pos.order'].create({
            'session_id': self.main_pos_config.current_session_id.id, 'partner_id': self.customer.id,
            'amount_tax': 0, 'amount_total': 10, 'amount_paid': 0, 'amount_return': 0,
            'lines': [(0, 0, {'product_id': self.plain.id, 'qty': 1, 'price_unit': 10, 'price_subtotal': 10,
                              'price_subtotal_incl': 10, 'customer_note': '50 x 30 cm\nwhite, 3 mm'})],
        })
        order = self._open_order()
        order.write({'note': 'Call before\nyou print', 'file_path': 'Z:\\jobs\\card.pdf'})
        item = self.env['shop.work.item'].create({
            'work_order_id': order.id, 'name': 'Plain Card', 'qty': 1, 'pos_line_ids': [(6, 0, sale.lines.ids)]})
        self.env['shop.work.step'].create({'item_id': item.id, 'station_id': printing.id})
        order.action_send_to_workshop()
        self.browser_js('/work/station/' + device.token, """
            const notes = [...document.querySelectorAll('.wo-note')].map((node) => node.innerText.trim());
            const expected = ['Customer Note: 50 x 30 cm\\nwhite, 3 mm', 'Note: Call before\\nyou print'];
            if (JSON.stringify(notes) === JSON.stringify(expected)) { console.log('test successful'); }
            else { console.error('notes: ' + JSON.stringify(notes)); }
        """, ready="!!document.querySelector('.wo-card')", login=None, timeout=90)
