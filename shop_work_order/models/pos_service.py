# Part of the shop_work_order module. See work-orders-module-spec.md.
import re
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from psycopg2.errors import UniqueViolation

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import html2plaintext, mute_logger

from .pos_order import PAID

ARABIC_INDIC_DIGITS = str.maketrans('٠١٢٣٤٥٦٧٨٩', '0123456789')  # decision D7
QUICK_OFFSETS = {
    'in_1h': timedelta(hours=1),
    'in_2h': timedelta(hours=2),
    'in_3h': timedelta(hours=3),
    'in_3d': timedelta(days=3),
}
QUICK_DAYS = {'tomorrow_10': 1, 'day_after_10': 2}
# A whole number without its country code has 7 to 10 digits (decision D13).
LOCAL_DIGITS_MIN = 7
LOCAL_DIGITS_MAX = 10
PHONE_DIGITS_MAX = 15  # with the country code, anywhere in the world
# The open orders the Orders screen lists; it says how many are left out.
OPEN_LIMIT = 500
# What one search shows: the open orders, then the last finished ones.
FOUND_OPEN_LIMIT = 100
FOUND_FINISHED_LIMIT = 20
FINISHED = ('state', 'in', ['done', 'cancel'])
OPEN = ('state', 'not in', ['done', 'cancel'])


class ShopWorkPos(models.AbstractModel):
    """Every method the POS calls. Each checks the POS group, then uses sudo() (decision D9)."""
    _name = 'shop.work.pos'
    _description = 'Shop Work Order POS service'

    # ----- helpers --------------------------------------------------------

    @api.model
    def _check_pos_user(self):
        if not self.env.user.has_group('point_of_sale.group_pos_user'):
            raise AccessError(_("Only point of sale users can use this."))

    @api.model
    def _dt(self, value):
        return fields.Datetime.to_datetime(value) if value else False

    @api.model
    def _normalize_phone(self, raw):
        return re.sub(r'\D', '', (raw or '').translate(ARABIC_INDIC_DIGITS))

    @api.model
    def _shop_country_code(self):
        """The country code of the company's country, for example '973'; '' without a country."""
        return str(self.env.company.sudo().country_id.phone_code or '')

    @api.model
    def _local_number(self, digits):
        """The number as dialled inside the country, without the 00, the shop's country code or the 0
        before it (decision D13). False when too short to be a whole number, as in a partial search."""
        number = digits.removeprefix('00')
        code = self._shop_country_code()
        # Some local numbers start like the code (965 12345 in Kuwait), so the rest must be a whole number.
        if code and number.startswith(code) and len(number) - len(code) >= LOCAL_DIGITS_MIN:
            number = number.removeprefix(code)
        number = number.removeprefix('0')
        return number if len(number) >= LOCAL_DIGITS_MIN else False

    @api.model
    def _number_to_save(self, raw):
        """The typed number with its country code: '+97333445566' (decision D13)."""
        digits = self._normalize_phone(raw)
        number = digits.removeprefix('00')
        code = self._shop_country_code()
        international = number != digits or '+' in raw
        if international and not (code and number.startswith(code)):
            return '+' + number  # another country
        local = self._local_number(digits)
        if code and local and len(local) <= LOCAL_DIGITS_MAX:
            return '+' + code + local
        return digits

    @api.model
    def _shop_local(self, dt_utc):
        calendar = self.env['shop.work.shop.hours']._shop_calendar()
        return dt_utc.replace(tzinfo=timezone.utc).astimezone(ZoneInfo(calendar.tz or 'UTC'))

    @api.model
    def _clock(self, local):
        """A shop-local time on the 12-hour clock: "3:00 PM", in Arabic "3:00 م" (the shop's request of
        19/12/2026). Latin digits, as everywhere in the module (spec 15.1)."""
        suffix = self.env._("AM") if local.hour < 12 else self.env._("PM")
        return '%d:%02d %s' % (local.hour % 12 or 12, local.minute, suffix)

    @api.model
    def _day_clock(self, dt_utc):
        """A UTC time as the shop reads it: "20/12 3:00 PM"."""
        local = self._shop_local(dt_utc)
        return '%s %s' % (local.strftime('%d/%m'), self._clock(local))

    @api.model
    def _clock_since(self, dt_utc):
        """"3:00 PM" today, "20/12 3:00 PM" for another day. False without a time."""
        if not dt_utc:
            return False
        local, now = self._shop_local(dt_utc), self._shop_local(self.env['shop.work.order']._now())
        return self._clock(local) if local.date() == now.date() else self._day_clock(dt_utc)

    @api.model
    def _local_day_bounds(self, day):
        """UTC naive (start, end) of a shop-local calendar day."""
        calendar = self.env['shop.work.shop.hours']._shop_calendar()
        zone = ZoneInfo(calendar.tz or 'UTC')
        start = datetime.combine(day, time(0, 0), tzinfo=zone)
        end = start + timedelta(days=1)
        return (start.astimezone(timezone.utc).replace(tzinfo=None),
                end.astimezone(timezone.utc).replace(tzinfo=None))

    @api.model
    def _partners_by_digits(self, digits, partial=False):
        """Customers with this number, whatever its formatting and with or without the country code
        (spec 7.2, 7.3). The number is the phone, the mobile, or a name that is only a number."""
        local = self._local_number(digits)
        if partial:
            patterns = ['%%%s%%' % (local or digits)]
        else:
            patterns = [digits]
            if local:
                code = self._shop_country_code()
                patterns += [start + local for start in ('', '0', '00', code, '00' + code, code + '0')]
        Partner = self.env['res.partner'].sudo()
        Partner.flush_model(['name', 'phone', 'mobile', 'active', 'company_id'])
        self.env.cr.execute(r"""
            SELECT id FROM (
                SELECT id,
                       regexp_replace(COALESCE(phone, ''), '\D', '', 'g') LIKE ANY(%(patterns)s)
                       OR regexp_replace(COALESCE(mobile, ''), '\D', '', 'g') LIKE ANY(%(patterns)s) AS by_phone,
                       COALESCE(name, '') !~ '[^0-9+(). -]'
                       AND regexp_replace(COALESCE(name, ''), '\D', '', 'g') LIKE ANY(%(patterns)s) AS by_name
                  FROM res_partner
                 WHERE active
                   AND (company_id IS NULL OR company_id = ANY(%(companies)s))
            ) AS numbers
             WHERE by_phone OR by_name
             ORDER BY by_phone DESC, id
        """, {
            'patterns': patterns,
            'companies': self.env.companies.ids,
        })
        return Partner.browse(row[0] for row in self.env.cr.fetchall())

    @api.model
    def _companies(self):
        """The lists read with sudo(), which skips the company rule of work orders (spec 11)."""
        return [('company_id', 'in', self.env.companies.ids)]

    @api.model
    def _ordered_steps(self, item):
        return item.step_ids.sorted(lambda s: (s.route, s.group, s.sequence, s.id))

    @api.model
    def _utc_string(self, value):
        return fields.Datetime.to_string(value) if value else False

    @api.model
    def _card(self, order):
        return {
            'id': order.id,
            'name': order.name,
            'partner': order.partner_id.name or False,
            'phone': order.phone or False,
            'state': order.state,
            # Approved by the customer and not sent yet: the state is still "approval", but it waits for us.
            'approved': order.state == 'approval' and bool(order.approved_at),
            'urgency': order.urgency,
            'urgent': order.urgent,
            'pressing': order._is_pressing(),
            'is_sample': order.is_sample,
            'is_delivery': order.is_delivery,
            'pickup': self._utc_string(order.pickup_datetime),
            'has_problem': order.has_problem,
            'workshop_alert': self._clock_since(order.workshop_alert_at),
            'location': order.location_id.name or False,
            'location_id': order.location_id.id or False,
            'contacted_at': self._utc_string(order.contacted_at),
            'delivery_at': self._utc_string(order.delivery_datetime),
            'delivery_out_at': self._utc_string(order.delivery_out_at),
            'customer_due': order.customer_due,
            'amount_due': order.amount_due,
            'on_account': bool(order.partner_id.wo_pays_on_account
                               or order.partner_id.commercial_partner_id.wo_pays_on_account),
            'items': [{
                'name': item.name,
                'qty': item.qty,
                'picked_up': bool(item.picked_up_at),
                # Where the item is now: only useful while the workshop has it.
                'steps': [{'station': step.station_id.name, 'state': step.state}
                          for step in self._ordered_steps(item)] if order.state == 'workshop' else [],
            } for item in order.item_ids],
        }

    # ----- customers and follow-ups (spec 7.2) ----------------------------

    @api.model
    def wo_find_or_create_customer(self, phone_raw):
        self._check_pos_user()
        digits = self._normalize_phone(phone_raw)
        if not digits:
            raise UserError(_("Enter a phone number."))
        Partner = self.env['res.partner'].sudo()
        partner = self._partners_by_digits(digits)[:1]
        if not partner:
            if not LOCAL_DIGITS_MIN <= len(digits.removeprefix('00')) <= PHONE_DIGITS_MAX:
                raise UserError(_("A phone number has 7 to 15 digits. Check the number."))
            number = self._number_to_save(phone_raw)
            partner = Partner.create({'name': number, 'phone': number})
        return {'id': partner.id, 'name': partner.name, 'phone': partner.phone or partner.mobile}

    @api.model
    def wo_open_card_for_partner(self, partner_id):
        self._check_pos_user()
        lead = self.env['crm.lead'].sudo().search([
            ('partner_id', '=', partner_id),
            ('type', '=', 'opportunity'),
            ('stage_id.is_won', '=', False),
            ('lost_reason_id', '=', False),
        ], limit=1)
        return lead.id or False

    @api.model
    def wo_create_followup(self, partner_id, phone, summary, next_at, waiting_on):
        self._check_pos_user()
        if not (summary or '').strip():
            raise UserError(_("Write what the customer wants."))
        # Two saves at the same moment both saw no open card and made one each. PostgreSQL refuses the second
        # write of the customer, and Odoo runs that save again (see shop.work.order._lock_row).
        self.env.cr.execute('UPDATE res_partner SET write_date = write_date WHERE id = %s', (partner_id,))
        Lead = self.env['crm.lead'].sudo()
        next_at = self._dt(next_at)
        lead_id = self.wo_open_card_for_partner(partner_id)
        if lead_id:
            lead = Lead.browse(lead_id)
            lead._wo_add_summary(summary, next_at, waiting_on)
        else:
            partner = self.env['res.partner'].sudo().browse(partner_id)
            lead = Lead._wo_create(partner, summary, next_at, waiting_on)
        return lead.id

    @api.model
    def wo_card_no_reply(self, lead_id, next_at, note=False):
        self._check_pos_user()
        return self.env['crm.lead'].sudo().browse(lead_id)._wo_no_reply(self._dt(next_at), note)

    @api.model
    def wo_card_close(self, lead_id, lost_reason_id):
        self._check_pos_user()
        self.env['crm.lead'].sudo().browse(lead_id).action_set_lost(lost_reason_id=lost_reason_id)
        return True

    @api.model
    def wo_card_close_no_reply(self, lead_id):
        """Close a card with the 'No reply' reason, after the suggestion (spec 7.2, criterion 10)."""
        reason = self.env.ref('shop_work_order.lost_reason_no_reply', raise_if_not_found=False)
        return self.wo_card_close(lead_id, reason.id if reason else False)

    @api.model
    def wo_sample_work_order(self, lead_id, pickup_datetime, note, urgent=False):
        """Sample work order: no POS order; the card's summary arrives in the note (spec 7.2)."""
        self._check_pos_user()
        lead = self.env['crm.lead'].sudo().browse(lead_id)
        order = self.env['shop.work.order'].sudo().create({
            'partner_id': lead.partner_id.id,
            'pickup_datetime': self._dt(pickup_datetime),
            'note': note,
            'urgent': urgent,
            'lead_id': lead.id,
            'is_sample': True,
            'company_id': (lead.company_id or self.env.company).id,
        })
        return order.id

    @api.model
    def wo_quick_time(self, preset):
        """Quick buttons (spec 7.1, 9.1). The time is a UTC string inside shop hours. "moved" is False, or says that the
        shop is closed at the time asked for, so this is its next opening."""
        self._check_pos_user()
        now = self.env['shop.work.order']._now()
        if preset in QUICK_OFFSETS:
            target = now + QUICK_OFFSETS[preset]
        elif preset in QUICK_DAYS:
            local = self._shop_local(now) + timedelta(days=QUICK_DAYS[preset])
            local = local.replace(hour=10, minute=0, second=0, microsecond=0)
            target = local.astimezone(timezone.utc).replace(tzinfo=None)
        else:
            raise UserError(_("Unknown time option."))
        hours = self.env['shop.work.shop.hours']
        result = hours._next_open_time(target)
        moved = False
        if result != target:
            day = hours._closed_day(target)
            moved = (_("The shop is closed on %s. This is the next time it opens.", day) if day
                     else _("The shop is closed then. This is the next time it opens."))
        return {'time': fields.Datetime.to_string(result), 'moved': moved}

    @api.model
    def wo_hours_warning(self, value):
        """What to say about a UTC time that somebody typed (spec 9.1): False while the shop is open then."""
        self._check_pos_user()
        return self.env['shop.work.shop.hours']._hours_warning(self._dt(value))

    @api.model
    def wo_due_count(self, day):
        """Open orders with a pickup on that shop-local day (spec 7.1)."""
        self._check_pos_user()
        start, end = self._local_day_bounds(fields.Date.to_date(day))
        return self.env['shop.work.order'].sudo().search_count(self._companies() + [
            ('pickup_datetime', '>=', start),
            ('pickup_datetime', '<', end),
            OPEN,
        ])

    # ----- search (spec 7.3) ----------------------------------------------

    @api.model
    def _partners_by_text(self, text):
        """The customers whose number has these digits; none for a search without digits."""
        digits = self._normalize_phone(text)
        return self._partners_by_digits(digits, partial=True) if digits else self.env['res.partner']

    @api.model
    def _orders_domain(self, text):
        """Orders by their number, or by the customer's name or phone number."""
        return self._companies() + [
            '|', '|', ('name', 'ilike', text), ('partner_id.name', 'ilike', text),
            ('partner_id', 'in', self._partners_by_text(text).ids),
        ]

    @api.model
    def wo_find(self, query):
        """The search of the Orders screen. A regular customer has many finished orders: the open ones come
        first, then the last finished ones, and "more" says how many are left out. The open follow-up cards
        are found by the same words, and by what is written on them (the check of 24/12/2026)."""
        self._check_pos_user()
        text = (query or '').strip()
        if not text:
            return {'orders': [], 'followups': [], 'more': 0}
        WO = self.env['shop.work.order'].sudo()
        domain = self._orders_domain(text)
        orders = (WO.search(domain + [OPEN], limit=FOUND_OPEN_LIMIT)
                  + WO.search(domain + [FINISHED], order='id desc', limit=FOUND_FINISHED_LIMIT))
        return {
            'orders': [self._card(order) for order in orders],
            'followups': self._find_followups(text),
            'more': WO.search_count(domain) - len(orders),
        }

    @api.model
    def _find_followups(self, text):
        partner_ids = self._partners_by_text(text).ids
        words = text.casefold()

        def matches(card):
            return card['partner_id'] in partner_ids or any(
                words in (written or '').casefold() for written in (card['name'], card['partner'], card['note']))

        return [card for card in self._followup_cards() if matches(card)]

    @api.model
    def wo_search_approved(self, order_id, query):
        """The orders "Previously Approved" can use for this one, the newest first (spec 7.4)."""
        self._check_pos_user()
        text = (query or '').strip()
        if not text:
            return []
        WO = self.env['shop.work.order'].sudo()
        orders = WO.search(self._orders_domain(text) + [('id', '!=', order_id)] + WO._approved_before(),
                           order='id desc', limit=FOUND_FINISHED_LIMIT)
        return [self._card(order) for order in orders]

    # ----- the Orders screen (spec 7.3) -----------------------------------

    @api.model
    def _things(self, alerts):
        """What there is to act on: an order with two alerts is one card in the list, and all the silent laptops
        are one line. The number on the buttons counts these (the check of 24/12/2026)."""
        def thing(alert):
            for record in ('order_id', 'lead_id', 'pos_order_id'):
                if alert.get(record):
                    return record, alert[record]
            return 'devices', alert['key']

        return len({thing(alert) for alert in alerts})

    @api.model
    def _followup_cards(self):
        """The open follow-up cards (spec 7.2): those waiting on us first, then by their time."""
        leads = self.env['crm.lead'].sudo().search([
            ('type', '=', 'opportunity'),
            ('stage_id.is_won', '=', False),
            ('waiting_on', '!=', False),
            ('company_id', 'in', [False, *self.env.companies.ids]),
        ])
        cards = []
        for lead in sorted(leads, key=lambda l: (l.waiting_on != 'us', l.next_followup_at or datetime.max)):
            cards.append({
                'id': lead.id,
                'name': lead.name,
                'partner': lead.partner_id.name or False,
                'partner_id': lead.partner_id.id or False,
                'phone': lead.partner_id.phone or lead.partner_id.mobile or False,
                'waiting_on': lead.waiting_on,
                'next_followup_at': self._utc_string(lead.next_followup_at),
                'no_reply_count': lead.no_reply_count,
                # The last three as written, with who and when; the note is all of them, for an order.
                'summaries': [html2plaintext(message.body) for message in lead._wo_comments()[:-4:-1]],
                'note': lead._wo_note(),
            })
        return cards

    @api.model
    def wo_orders_summary(self):
        """Counts and cards for the Orders screen (spec 7.3)."""
        self._check_pos_user()
        WO = self.env['shop.work.order'].sudo()
        alerts = self.env['shop.work.alerts']._compute()
        open_domain = self._companies() + [OPEN]
        open_orders = WO.search(open_domain, order='urgent desc, pickup_datetime, id', limit=OPEN_LIMIT)
        tabs = {state: [] for state in ('design', 'approval', 'workshop', 'ready', 'delivery')}
        for order in open_orders:
            # A ready delivery order waits for its delivery, not on the shelf: its own tab (the shop's
            # request of 19/12/2026). Before that it stays in its stage, for the designer and the workshop.
            tab = 'delivery' if order.state == 'ready' and order.is_delivery else order.state
            tabs[tab].append(self._card(order))
        return {
            'count': self._things(alerts),
            # The sound follows this one, so a new problem on a late order is heard too (criterion 21).
            'alert_count': len(alerts),
            'alerts': [{k: (fields.Datetime.to_string(v) if isinstance(v, datetime) else v)
                        for k, v in alert.items()} for alert in alerts],
            'tabs': tabs,
            'hidden_orders': WO.search_count(open_domain) - len(open_orders),
            'followups': self._followup_cards(),
        }

    # ----- handover (spec 7.5) -------------------------------------------

    @api.model
    def wo_handover_due(self, config_id):
        self._check_pos_user()
        local = self._shop_local(self.env['shop.work.order']._now())
        marked = self.env['shop.work.handover'].sudo().search([
            ('config_id', '=', config_id), ('day', '=', local.date()),
        ]).mapped('time_str')
        due = []
        for due_time in self.env['shop.work.config']._handover_times():
            label = due_time.strftime('%H:%M')
            if local.time() >= due_time and label not in marked:
                due.append(label)
        return due

    @api.model
    def wo_handover_mark(self, config_id, time_str):
        self._check_pos_user()
        local = self._shop_local(self.env['shop.work.order']._now())
        Handover = self.env['shop.work.handover'].sudo()
        if time_str not in Handover.search([
            ('config_id', '=', config_id), ('day', '=', local.date()),
        ]).mapped('time_str'):
            try:
                with mute_logger('odoo.sql_db'), self.env.cr.savepoint():
                    Handover.create({'config_id': config_id, 'day': local.date(), 'time_str': time_str})
            except UniqueViolation:
                pass  # another computer of this till answered at the same moment
        return True

    # ----- order actions dispatched from the POS (spec 7.4) ---------------

    @api.model
    def wo_pos_action(self, order_id, action, payload=None):
        self._check_pos_user()
        payload = payload or {}
        WO = self.env['shop.work.order'].sudo()
        order = WO.browse(order_id).exists()
        if not order:
            raise UserError(_("This work order no longer exists."))
        Step = self.env['shop.work.step'].sudo()

        def step_of_order():
            step = Step.browse(payload['step_id']).exists()
            if not step or step.work_order_id != order:
                raise UserError(_("This step does not belong to the work order."))
            return step

        actions = {
            'sent_to_customer': lambda: order.action_sent_to_customer(self._dt(payload.get('followup_at'))),
            'changes_requested': lambda: order.action_changes_requested(payload.get('note', '')),
            'customer_approved': lambda: order.action_customer_approved(),
            'set_approval_followup': lambda: order.action_set_approval_followup(self._dt(payload['followup_at'])),
            'previously_approved': lambda: order.action_previously_approved(WO.browse(payload['source_id'])),
            'set_location': lambda: order.action_set_location(
                self.env['shop.work.location'].sudo().browse(payload['location_id'])),
            'contacted': lambda: order.action_contacted(),
            'picked_up': lambda: order.action_picked_up(),
            'schedule_delivery': lambda: order.action_schedule_delivery(self._dt(payload['delivery_datetime'])),
            'out_for_delivery': lambda: order.action_out_for_delivery(),
            'partial_pickup': lambda: order.action_partial_pickup(payload.get('item_ids') or []),
            'delivered': lambda: order.action_delivered(),
            'returned': lambda: order.action_returned(),
            'back_to_ready': lambda: order.action_back_to_ready(),
            'set_urgent': lambda: order.write({'urgent': bool(payload.get('urgent'))}),
            'alert_workshop': lambda: order.action_alert_workshop(),
            'clear_workshop_alert': lambda: order.action_clear_workshop_alert(),
            'set_pickup': lambda: order.write({'pickup_datetime': self._dt(payload['pickup_datetime'])}),
            'cancel': lambda: order.action_cancel(),
            'step_done': lambda: step_of_order().action_done(),
            'step_undo': lambda: step_of_order().action_undo(),
            'step_problem': lambda: step_of_order().action_problem(payload.get('reason', '')),
            'step_retry': lambda: step_of_order().action_retry(),
            'return_to_design': lambda: order.action_return_to_design(),
            'send_to_workshop': lambda: order.action_send_to_workshop(),
        }
        if action not in actions:
            raise UserError(_("Unknown action: %s") % action)
        actions[action]()
        return True

    # ----- saved routes (spec 7.4) ----------------------------------------

    @api.model
    def wo_routes_list(self):
        self._check_pos_user()
        routes = self.env['shop.work.route'].sudo().search([])
        return [{
            'id': route.id,
            'name': route.name,
            'lines': [{'station_id': line.station_id.id, 'group': line.group} for line in route.line_ids],
        } for route in routes]

    @api.model
    def wo_route_save(self, name, lines):
        self._check_pos_user()
        route = self.env['shop.work.route'].sudo().create({
            'name': name,
            'line_ids': [(0, 0, {'station_id': line['station_id'], 'group': line['group']}) for line in lines],
        })
        return route.id

    # ----- tickets (spec 7.6) ---------------------------------------------

    @api.model
    def wo_ticket_data(self, order_id):
        self._check_pos_user()
        order = self.env['shop.work.order'].sudo().browse(order_id)
        return {
            'number': order.name,
            'version': order.ticket_version,
            'pickup': fields.Datetime.to_string(order.pickup_datetime) if order.pickup_datetime else False,
            'urgent': order.urgent,
            'is_sample': order.is_sample,
            # No phone: the workshop does not need the customer's number (the shop's decision, 19/12/2026).
            'note': order.note or False,
            'items': [{
                'name': item.name,
                'qty': item.qty,
                'customer_note': item.customer_note or False,
                'file_path': item.file_path or order.file_path or False,
                'steps': [{
                    'station': step.station_id.name,
                    'route': step.route,
                    'group': step.group,
                    'file_path': step.file_path or False,
                } for step in self._ordered_steps(item)],
            } for item in order.item_ids if item.step_ids],  # an item with no station is not workshop work
        }

    # ----- delivery receipts (spec 7.1) -----------------------------------

    @api.model
    def wo_delivery_candidates(self, order_id):
        self._check_pos_user()
        candidates = self.env['pos.order'].sudo().browse(order_id)._wo_open_orders_for_delivery()
        return [self._card(wo) for wo in candidates]

    @api.model
    def wo_delivery_apply(self, order_id, work_order_ids=None, separate=False):
        self._check_pos_user()
        receipt = self.env['pos.order'].sudo().browse(order_id)
        Link = self.env['shop.work.delivery.link'].sudo()
        link = Link.search([('pos_order_id', '=', receipt.id)], limit=1)
        candidates = receipt._wo_open_orders_for_delivery()
        selected = candidates.filtered(lambda wo: wo.id in (work_order_ids or []))
        if selected and not separate:
            selected.write({'is_delivery': True})
            values = {'state': 'done', 'work_order_ids': [(6, 0, selected.ids)]}
            if link:
                link.write(values)
            else:
                Link.create(dict(values, pos_order_id=receipt.id, partner_id=receipt.partner_id.id))
            receipt.wo_delivery_processed = True
        else:
            receipt._wo_create_delivery_only()
            if link:
                link.write({'state': 'done'})
            else:
                Link.create({'pos_order_id': receipt.id, 'partner_id': receipt.partner_id.id, 'state': 'done'})
        return True

    @api.model
    def wo_delivery_defer(self, order_id):
        self._check_pos_user()
        self.env['pos.order'].sudo().browse(order_id)._wo_defer_delivery()
        return True

    # ----- a receipt that is already paid (the shop's request of 28/12/2026) ---

    @api.model
    def _paid_receipt(self, order_id):
        """The receipt, read with the cashier's own rights first: sudo() skips the company rule (spec 11)."""
        self._check_pos_user()
        receipt = self.env['pos.order'].browse(order_id)
        receipt.check_access('read')
        receipt = receipt.sudo()
        if receipt.state not in PAID:
            raise UserError(_("This receipt is not paid yet."))
        return receipt

    @api.model
    def _check_something_to_make(self, receipt):
        if not receipt._wo_default_lines():
            raise UserError(_("There is nothing to make on this receipt: its products were refunded, "
                              "or it has only a delivery."))

    @api.model
    def wo_receipt_work_order(self, order_id):
        """What the Work Order button of a paid receipt does: open the order with this id, or make one. A receipt
        with nothing to make is refused. "cancelled" is the number of the order it had before."""
        receipt = self._paid_receipt(order_id)
        work_order = receipt._wo_in_use()
        if not work_order:
            self._check_something_to_make(receipt)
        return {'id': work_order.id, 'cancelled': not work_order and receipt.wo_name}

    @api.model
    def wo_create_from_receipt(self, order_id, pickup_datetime, urgent=False, note=False, partner_id=False):
        """Make the work order of a paid receipt. One receipt has one work order (rule 9.2). The customer is the
        one on the receipt; partner_id is the choice of the cashier when it has none."""
        receipt = self._paid_receipt(order_id)
        work_order = receipt._wo_in_use()
        if work_order:
            raise UserError(_("This receipt already has the work order %s.") % work_order.name)
        self._check_something_to_make(receipt)
        partner = receipt.partner_id or self.env['res.partner'].sudo().browse(partner_id).exists()
        if not partner:
            raise UserError(_("A work order and a delivery need a customer. Choose a customer first."))
        work_order = receipt._wo_create_later(partner, {
            'wo_pickup_datetime': self._dt(pickup_datetime),
            'wo_urgent': urgent,
            'wo_note': note,
        })
        return {'id': work_order.id, 'name': work_order.name}

    # ----- POS settings and the route builder (spec 7.1, 7.4) --------------

    @api.model
    def wo_config(self):
        self._check_pos_user()
        delivery = self.env['pos.order']._wo_delivery_product_id()
        return {
            'delivery_product_id': delivery or False,
            'reminder_categ_ids': self.env['shop.work.config']._reminder_categ_ids().ids,
            'handover_times': [t.strftime('%H:%M') for t in self.env['shop.work.config']._handover_times()],
        }

    @api.model
    def wo_save_items(self, order_id, items, file_path=False):
        """Replace the items and steps of an order still in design or approval (spec 7.4).

        items: [{'id' (existing item), 'name', 'qty', 'product_id' (optional), 'file_path' (optional),
                 'steps': [{'station_id', 'route', 'group', 'file_path' (optional)}]}]
        Items and steps may also carry the picture of their path: 'preview_image' (a new picture, base64),
        'image_from_item' (the item's picture) or 'image_from_step' (the picture of a step before this save).
        Without one of them the record has no picture. Pictures already saved are not sent again.
        Existing items are updated in place, so finished steps survive a Return to Design (spec 6.1).
        An item that came from the receipt keeps the name and quantity it was sold with (the shop's request
        of 19/12/2026): what the dialog sends for them is ignored. Merging and splitting are gone with it.
        """
        self._check_pos_user()
        order = self.env['shop.work.order'].sudo().browse(order_id).exists()
        if not order or order.state not in ('design', 'approval'):
            raise UserError(_("Items can be changed only before the order is sent to the workshop."))
        Item = self.env['shop.work.item'].sudo()
        before = order.item_ids
        sold = any(item._from_receipt() for item in before)
        kept = Item
        order.file_path = file_path or False
        for index, values in enumerate(items or [], start=1):
            item_values = {
                'work_order_id': order.id,
                'sequence': index * 10,
                'name': values.get('name') or _("Item"),
                'qty': values.get('qty') or 1.0,
                'product_id': values.get('product_id') or False,
                'file_path': values.get('file_path') or False,
            }
            item = before.filtered(lambda i, item_id=values.get('id'): i.id == item_id)
            image_of = self._previews_before(item)
            item_values['preview_image'] = image_of(values)
            if item:
                if item._from_receipt():
                    for name in ('name', 'qty', 'product_id'):
                        item_values.pop(name)
                item.write(item_values)
            elif sold:
                raise UserError(_("Items are added by hand only on an order without a receipt, such as a sample."))
            else:
                item = Item.create(item_values)
            self._save_steps(item, values.get('steps') or [], image_of)
            kept |= item
        removed = before - kept
        if any(item._from_receipt() for item in removed):
            raise UserError(_("An item sold on the receipt cannot be deleted. Give it no station if the "
                              "workshop has nothing to do for it."))
        removed.step_ids.unlink()  # refuses finished steps (spec 9.5)
        removed.unlink()
        return order.id

    @api.model
    def wo_save_and_send(self, order_id, items, file_path=False):
        """Save the items and send the order in one transaction, so a refusal changes nothing (spec 6.1)."""
        self.wo_save_items(order_id, items, file_path)
        return self.env['shop.work.order'].sudo().browse(order_id).action_send_to_workshop()

    @api.model
    def _previews_before(self, item):
        """The pictures of an item and its steps as they are before a save, and the function that gives the
        picture one record of the payload asks for (see wo_save_items)."""
        item_image = item.preview_image if item and item.with_context(bin_size=True).preview_image else False
        step_images = {step.id: step.preview_image for step in item.step_ids
                       if step.with_context(bin_size=True).preview_image}

        def image_of(values):
            if values.get('preview_image'):
                return values['preview_image']
            if values.get('image_from_item'):
                return item_image
            return step_images.get(values.get('image_from_step')) or False
        return image_of

    @api.model
    def _save_steps(self, item, steps, image_of=lambda values: values.get('preview_image') or False):
        """Set the routes of one item. Finished steps keep their record and their times."""
        Step = self.env['shop.work.step'].sudo()
        done = item.step_ids.filtered(lambda s: s.state == 'done')
        (item.step_ids - done).unlink()
        for index, values in enumerate(steps, start=1):
            position = {
                'route': values.get('route') or 1,
                'group': values.get('group') or 1,
                'sequence': index * 10,
                'file_path': values.get('file_path') or False,
                'preview_image': image_of(values),
            }
            finished = done.filtered(lambda s, station=values['station_id'], route=position['route']:
                                     s.station_id.id == station and s.route == route)[:1]
            if finished:
                finished.write(position)
                done -= finished
            else:
                Step.create(dict(position, item_id=item.id, station_id=values['station_id']))
        if done:
            raise UserError(_("A finished step cannot be deleted."))

    @api.model
    def wo_order_detail(self, order_id):
        """Everything the details screen needs for one order (spec 7.4)."""
        self._check_pos_user()
        order = self.env['shop.work.order'].sudo().browse(order_id).exists()
        if not order:
            raise UserError(_("This work order no longer exists."))
        return {
            'card': self._card(order),
            'note': order.note or False,
            'delivery_note': order.delivery_note or False,
            'file_path': order.file_path or False,
            'revision_count': order.revision_count,
            'ticket_version': order.ticket_version,
            # What the designer must read (the shop's request of 19/12/2026): the last change request while
            # the order is back in design, and everything written on the order.
            'change_request': {
                'note': order.change_request or '',
                'when': self._day_clock(order.change_request_at),
                'author': order.change_request_user_id.name or '',
            } if order.state == 'design' and order.change_request_at else False,
            'notes': self._notes(order),
            # A part first (the shop's request of 19/12/2026): the finished items not handed over yet.
            'partial_items': [{'id': item.id, 'name': item.name, 'qty': item.qty,
                               'customer_note': item.customer_note or False}
                              for item in order._partial_items()],
            # What the customer must pay before the order leaves; 0 when nothing, or paid on account.
            'owed': order._customer_owes() if order.state == 'ready' else 0,
            # The send dialog opens after the customer's approval, now or earlier (spec 7.4).
            'can_send': bool((order.state in ('design', 'approval') and order.approved_at)
                             or (order.state == 'design' and order.pre_approved_from_id)),
            'items': [{
                'id': item.id,
                'name': item.name,
                'qty': item.qty,
                'customer_note': item.customer_note or False,
                'product_id': item.product_id.id or False,
                'file_path': item.file_path or False,
                'image_thumb': self._thumb(item),
                'locked': item._from_receipt(),
                'picked_up': '%s · %s' % (self._day_clock(item.picked_up_at), item.picked_up_by.name or '')
                if item.picked_up_at else False,
                'steps': [{
                    'id': step.id,
                    'station_id': step.station_id.id,
                    'station': step.station_id.name,
                    'route': step.route,
                    'group': step.group,
                    'file_path': step.file_path or False,
                    'image_thumb': self._thumb(step),
                    'state': step.state,
                    'problem_reason': step.problem_reason or False,
                } for step in self._ordered_steps(item)],
            } for item in order.item_ids],
            'stations': [{'id': s.id, 'name': s.name, 'color': s.color, 'requires_file': s.requires_file}
                         for s in self.env['shop.work.station'].sudo().search([('active', '=', True)])],
            'locations': [{'id': loc.id, 'name': loc.name}
                          for loc in self.env['shop.work.location'].sudo().search([('active', '=', True)])],
        }

    @api.model
    def _thumb(self, record):
        """The small picture of an item or a step, base64, for the send dialog; False without one."""
        thumb = record.preview_image_256
        return thumb.decode() if isinstance(thumb, bytes) else (thumb or False)

    @api.model
    def _notes(self, order):
        """Everything people wrote on the order, the newest first: change requests and the notes and messages of
        the backend. Odoo's own lines ("created", changes of a field) are left out."""
        messages = self.env['mail.message'].sudo().search([
            ('model', '=', 'shop.work.order'), ('res_id', '=', order.id),
            ('message_type', '=', 'comment'),
        ], order='date desc, id desc', limit=50)
        notes = []
        for message in messages:
            text = html2plaintext(message.body or '').strip()
            if text:
                notes.append({
                    'text': text,
                    'when': self._day_clock(message.date),
                    'author': message.author_id.name or '',
                })
        return notes

    @api.model
    def wo_card_won(self, lead_id, order_id=False):
        """Close a follow-up card as won (spec 7.1, criterion 13). order_id is the receipt it became: what is
        written on the card goes to the note for the workshop (the shop's request of 28/12/2026). Returns that
        note, for the copy of the receipt at the till."""
        self._check_pos_user()
        lead = self.env['crm.lead'].sudo().browse(lead_id).exists()
        if not lead:
            return False
        lead.action_set_won()
        return self._paid_receipt(order_id)._wo_add_to_note(lead._wo_note()) if order_id else False

    @api.model
    def wo_lost_reasons(self):
        """Lost reasons for closing a follow-up card (spec 5.5, 7.2)."""
        self._check_pos_user()
        return [{'id': reason.id, 'name': reason.name}
                for reason in self.env['crm.lost.reason'].sudo().search([])]
