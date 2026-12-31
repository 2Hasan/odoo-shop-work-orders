# Part of the shop_work_order module. See work-orders-module-spec.md.
import base64
import hmac
import json
from datetime import timedelta

from markupsafe import Markup
from werkzeug.wrappers import Response

from odoo import _, fields, http
from odoo.exceptions import UserError
from odoo.http import request
from odoo.tools import file_open
from odoo.tools.mimetypes import guess_mimetype

LAST_SEEN_INTERVAL = timedelta(seconds=60)  # spec 10.8: last_seen is written at most once a minute
UNDO_WINDOW = timedelta(seconds=60)  # spec 6.1
ACTIONS = ('done', 'undo', 'problem', 'ping')


def _station_file(name):
    """The content of a station file, for the page itself. As a link it needs Odoo to serve the module's
    static folder, which Odoo lists only when it starts: without a restart after the module was added, the
    page was white. A link also lets the laptops keep the old file after an update."""
    with file_open('shop_work_order/static/src/station/' + name) as handle:
        return Markup(handle.read())


def _json(data, status=200):
    return Response(json.dumps(data, default=str), status=status, content_type='application/json')


def _not_found():
    # Returned, not raised: request.not_found() would only log a warning when returned (spec 10.8).
    return Response('Not found', status=404, content_type='text/plain')


def _strings(lang):
    """Translated strings for the station page (spec 15.1), translated on the server in the device's language."""
    env = request.env(context=dict(request.env.context, lang=lang))
    return {
        'title': env._("Shop work"),
        'start': env._("Start"),
        'tap_to_enable_sound': env._("Tap to enable sound"),
        'connection_lost': env._("Connection lost"),
        'your_work': env._("Your work"),
        'coming_up': env._("Coming up"),
        'done': env._("Done"),
        'undo': env._("Undo"),
        'problem': env._("Problem"),
        'copy': env._("Copy"),
        'next': env._("Next"),
        'last_step': env._("Last step"),
        'waiting_for': env._("Waiting for"),
        'ticket_version': env._("Ticket version"),
        'urgent': env._("Urgent"),
        'alert': env._("Alert"),
        'from_the_cashier': env._("Alert from the cashier"),
        'note': env._("Note:"),
        'customer_note': env._("Customer Note:"),
        'sample': env._("Sample"),
        'wrong_file': env._("Wrong file"),
        'missing_material': env._("Missing material"),
        'machine_fault': env._("Machine fault"),
        'other': env._("Other"),
        'what_problem': env._("What is the problem?"),
        'send': env._("Send"),
        'cancel': env._("Cancel"),
        'show_larger': env._("Show larger"),
        'close': env._("Close"),
    }


class ShopWorkStationController(http.Controller):

    # ----- device lookup (decision D6) ------------------------------------

    def _device(self, token):
        """Find the device by token, then compare. Returns None on mismatch or an inactive device."""
        if not token:
            return None
        device = request.env['shop.work.device'].sudo().search([('token', '=', token)], limit=1)
        if not device or not hmac.compare_digest(device.token or '', token) or not device.active:
            return None
        # Station names, messages and errors follow the device's language (spec 15.1).
        installed = request.env['res.lang'].sudo().search_count([('code', '=', device.lang)])
        request.update_context(lang=device.lang if installed else 'en_US')
        return request.env['shop.work.device'].sudo().browse(device.id)

    def _touch(self, device):
        now = fields.Datetime.now()
        if not device.last_seen or now - device.last_seen > LAST_SEEN_INTERVAL:
            device.write({'last_seen': now})

    # ----- page -----------------------------------------------------------

    @http.route('/work/station/<string:token>', type='http', auth='public', website=False,
                sitemap=False, methods=['GET'])
    def station_page(self, token, **kwargs):
        device = self._device(token)
        if not device:
            return _not_found()
        self._touch(device)
        strings = _strings(device.lang)
        rendered = request.env['ir.qweb'].with_context(lang=device.lang)._render(
            'shop_work_order.station_page', {
                'token': token,
                'lang': device.lang,
                'dir': 'rtl' if device.lang == 'ar_001' else 'ltr',
                'display_only': device.display_only,
                'strings_json': Markup(json.dumps(strings).replace('<', '\\u003c')),
                'title': strings['title'],
                'css': _station_file('station.css'),
                'js': _station_file('station.js'),
            },
        )
        return Response('<!DOCTYPE html>\n' + str(rendered), content_type='text/html; charset=utf-8')

    # ----- data (spec 10.8) -----------------------------------------------

    def _step_card(self, step):
        """What the work needs, and nothing about the customer: neither the name nor the number, which is the name of
        most (the shop's request of 31/12/2026)."""
        order = step.work_order_id
        item = step.item_id
        route = step._route_steps()  # another route of the item is other work, not this one's next
        later = route.filtered(lambda s: s.group > step.group and s.state not in ('done', 'cancel'))
        next_group = min(later.mapped('group')) if later else False
        previous = route.filtered(lambda s: s.group < step.group and s.state != 'done')
        return {
            'id': step.id,
            'state': step.state,
            'station_id': step.station_id.id,
            'station': step.station_id.name,
            'order_number': order.name,
            'ticket_version': order.ticket_version,
            'item': item.name,
            'qty': item.qty,
            'customer_note': item.customer_note or False,
            'urgency': order.urgency,
            'urgent': order.urgent,
            'alert': request.env['shop.work.pos']._clock_since(order.workshop_alert_at),
            'is_sample': order.is_sample,
            'pickup': fields.Datetime.to_string(order.pickup_datetime) if order.pickup_datetime else False,
            'pickup_text': request.env['shop.work.pos']._day_clock(order.pickup_datetime)
            if order.pickup_datetime else False,
            'note': order.note or False,
            'file_path': step._path(),
            # A version of the picture, so the browser asks again only when it changed; False without one.
            'image': self._image_version(step),
            'next': [s.station_id.name for s in later.filtered(lambda s: s.group == next_group)]
            if next_group else [],
            'waiting_for': [s.station_id.name for s in previous],
            'problem_reason': step.problem_reason or False,
        }

    def _image_version(self, step):
        owner = step._preview_owner()
        return '%s-%s-%s' % (owner._name, owner.id, owner.write_date.timestamp()) if owner else False

    def _undo_cards(self, device, now):
        """Steps finished on this device's stations that can still be undone (spec 6.1, 7.8)."""
        steps = request.env['shop.work.step'].sudo().search([
            ('station_id', 'in', device.station_ids.ids),
            ('state', '=', 'done'),
            ('done_at', '>', now - UNDO_WINDOW),
            ('work_order_id.state', 'in', ['workshop', 'ready']),
        ], order='done_at desc')
        return [{
            'id': step.id,
            'order_number': step.work_order_id.name,
            'item': step.item_id.name,
            'station': step.station_id.name,
        } for step in steps if not step._has_left()
            and not any(s.state in ('done', 'problem') for s in step.unlocked_step_ids)]

    def _payload(self, device):
        Step = request.env['shop.work.step'].sudo()
        now = fields.Datetime.now()
        stations = request.env['shop.work.station'].sudo().search([('active', '=', True)])
        # Only orders in the workshop: steps of unsent or returned orders stay off every screen (criterion 22).
        open_steps = Step.search([
            ('work_order_id.state', '=', 'workshop'),
            ('state', 'in', ['ready', 'problem', 'waiting']),
            ('station_id', 'in', stations.ids),
        ])
        counts = []
        for station in stations:
            station_steps = open_steps.filtered(lambda s, st=station: s.station_id == st)
            ready = station_steps.filtered(lambda s: s.state == 'ready')
            urgent = ready.filtered('work_order_id.urgent')
            # Also a step with a problem: the cashier wants somebody to look at it now.
            alerted = station_steps.filtered(lambda s: s.state != 'waiting' and s.work_order_id.workshop_alert_at)
            counts.append({
                'id': station.id,
                'name': station.name,
                'beep_count': station.beep_count,
                'ready_count': len(ready),
                'ready_step_ids': ready.ids,
                # Numbers like the others: no screen gets the orders of another station (spec 7.8).
                'urgent_count': len(urgent),
                'urgent_step_ids': urgent.ids,
                'alert_count': len(alerted),
                # Alerted again, it is another key, and it sounds again.
                'alert_keys': ['%d-%d' % (s.id, s.work_order_id.workshop_alert_at.timestamp()) for s in alerted],
                'problem': any(s.state == 'problem' for s in station_steps),
                'late': any(s.work_order_id.urgency == 'late' for s in station_steps),
            })
        own, undo = [], []
        if not device.display_only:
            own_steps = open_steps.filtered(lambda s: s.station_id in device.station_ids)
            own = [self._step_card(step) for step in own_steps]
            undo = self._undo_cards(device, now)
        return {
            'server_now': fields.Datetime.to_string(now),
            'device': {
                'id': device.id,
                'name': device.name,
                'display_only': device.display_only,
                'audio_ok': device.audio_ok,
                'station_ids': device.station_ids.ids,
            },
            'stations': counts,
            'own_steps': own,
            'undo_steps': undo,
            'beep_interval_seconds': request.env['shop.work.config']._param('beep_interval_seconds'),
        }

    @http.route('/work/station/<string:token>/data', type='http', auth='public', csrf=False,
                methods=['GET'], sitemap=False)
    def station_data(self, token, **kwargs):
        device = self._device(token)
        if not device:
            return _not_found()
        self._touch(device)
        return _json(self._payload(device))

    @http.route('/work/station/<string:token>/image/<int:step_id>', type='http', auth='public',
                methods=['GET'], sitemap=False)
    def station_image(self, token, step_id, size='small', **kwargs):
        """The picture of a step's design (the shop's request of 19/12/2026): only for a device of that step's
        station, never for a General Display."""
        device = self._device(token)
        if not device or device.display_only:
            return _not_found()
        step = request.env['shop.work.step'].sudo().browse(step_id).exists()
        if not step or step.station_id not in device.station_ids:
            return _not_found()
        owner = step._preview_owner()
        if not owner:
            return _not_found()
        data = base64.b64decode(owner.preview_image if size == 'full' else owner.preview_image_256)
        return Response(data, content_type=guess_mimetype(data, default='image/png'),
                        headers={'Cache-Control': 'private, max-age=86400'})

    # ----- actions (spec 10.8) --------------------------------------------

    def _body(self):
        raw = request.httprequest.get_data() or b'{}'  # kept: Odoo may run the request again (_lock_row)
        try:
            body = json.loads(raw.decode('utf-8'))
        except (ValueError, UnicodeDecodeError):
            return {}
        return body if isinstance(body, dict) else {}

    @http.route('/work/station/<string:token>/<string:action>', type='http', auth='public',
                csrf=False, methods=['POST'], sitemap=False)
    def station_action(self, token, action, **kwargs):
        if action not in ACTIONS:
            return _not_found()
        device = self._device(token)
        if not device:
            return _not_found()
        body = self._body()
        if action == 'ping':
            device.sudo().write({'audio_ok': bool(body.get('audio_ok', True))})
            self._touch(device)
            return _json({'ok': True})
        if device.display_only:
            return _json({'error': _("Not allowed on a General Display.")}, status=403)
        step_id = body.get('step_id')
        step = request.env['shop.work.step'].sudo().browse(step_id if isinstance(step_id, int) else 0).exists()
        if not step or step.station_id not in device.station_ids:
            return _json({'error': _("This step is not on one of this device's stations.")}, status=403)
        try:
            if action == 'done':
                step.action_done(device=device.sudo())
            elif action == 'undo':
                step.action_undo()
            elif action == 'problem':
                step.action_problem(body.get('reason'))
        except UserError as exc:
            return _json({'error': str(exc)}, status=409)
        self._touch(device)
        return _json({'ok': True})
