# Part of the shop_work_order module. See work-orders-module-spec.md.
import json
import re
import threading
from datetime import datetime, timedelta
from unittest import mock

from psycopg2.errorcodes import SERIALIZATION_FAILURE
from psycopg2.errors import SerializationFailure

from odoo import fields
from odoo.tests import HttpCase, tagged
from odoo.tools import file_open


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
        self.assertEqual((laser['next'], laser['parallel_with'], laser['file_path']), ([], [], 'Z:\\cut.dxf'))
        printed = card(self.printing_device, printing)
        self.assertEqual((printed['next'], printed['parallel_with'], printed['file_path']),
                         ([self.gluing.name], [], 'Z:\\a.pdf'))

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
        """Criteria 20, 22, 45 and 46: Done, Undo, an open menu across a refresh, Arabic text, Latin digits.
        A customer named by a phone number reads from left to right."""
        self.order.partner_id.name = '+973 3900 1122'
        self.order.note = 'Blue vinyl'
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
                const number = document.createTreeWalker(one('.wo-customer'), NodeFilter.SHOW_TEXT).nextNode();
                const leftOf = (offset) => {
                    const range = document.createRange();
                    range.setStart(number, offset);
                    range.setEnd(number, offset + 1);
                    return range.getBoundingClientRect().left;
                };
                check('the number reads left to right', leftOf(0) < leftOf('+973 3900 1122'.length - 1));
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
