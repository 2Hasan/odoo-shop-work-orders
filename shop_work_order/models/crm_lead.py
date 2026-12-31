# Part of the shop_work_order module. See work-orders-module-spec.md.
import re

from odoo import _, api, fields, models
from odoo.tools import html2plaintext

# A follow-up ends with " (20/12 3:00 PM, Ali)". Until 18.0.1.3.0 the time was "20/12 15:00", in the first version
# "2026-12-20 15:00:00". A name can have brackets of its own, and so can what was written before it.
WHO_AND_WHEN = re.compile(r'(.*)\s\((?:\d{4}-)?\d\d[-/]\d\d \d{1,2}:\d\d[^,،()]*[,،] .*\)$', re.DOTALL)


class CrmLead(models.Model):
    _inherit = 'crm.lead'

    waiting_on = fields.Selection(
        [('customer', 'Waiting on customer'), ('us', 'Customer waiting on us')],
        string='Waiting on', copy=False,
    )
    next_followup_at = fields.Datetime(string='Next follow-up', copy=False)
    no_reply_count = fields.Integer(string='No reply count', default=0, copy=False)
    work_order_ids = fields.One2many('shop.work.order', 'lead_id', string='Work orders')
    last_summary = fields.Text(string='Latest summary', copy=False)
    converted = fields.Boolean(string='Converted to order', default=False, copy=False)

    def _wo_add_summary(self, text, next_at, waiting_on=None):
        """Post a follow-up note with text, time and user; reset the no-reply count (spec 5.5)."""
        for lead in self:
            values = {'next_followup_at': next_at, 'no_reply_count': 0}
            if waiting_on:
                values['waiting_on'] = waiting_on
            if text:
                values['last_summary'] = text  # for the CRM app; an order takes _wo_note()
            lead.write(values)
            lead.message_post(message_type='comment', subtype_xmlid='mail.mt_note', body=_("%(text)s (%(time)s, %(user)s)") % {
                'text': text,
                'time': self.env['shop.work.pos']._day_clock(fields.Datetime.now()),
                'user': self.env.user.name,
            })
        return True

    def _wo_no_reply(self, next_at, note=False):
        """Count a 'No reply', with what happened on the call when it is given (the shop's request of
        19/12/2026). Returns True when the close suggestion threshold is reached."""
        self.ensure_one()
        self.write({'no_reply_count': self.no_reply_count + 1, 'next_followup_at': next_at})
        note = (note or '').strip()
        body = _("No reply: %s", note) if note else _("No reply")
        self.message_post(message_type='comment', subtype_xmlid='mail.mt_note', body=body)
        enough = self.env['shop.work.config']._param('suggest_close_no_reply')
        return bool(enough) and self.no_reply_count >= enough  # 0: never suggest it

    def _wo_comments(self):
        """What people wrote on the card, here and in the CRM app, the oldest first."""
        self.ensure_one()
        return self.message_ids.filtered(lambda message: message.message_type == 'comment' and message.body).sorted('id')

    def _wo_note(self):
        """The note for the workshop of an order made from this card (spec 7.2): everything written on it, without
        who wrote it and when, and without the calls nobody answered. The order got only the last follow-up: the
        size and the colour written before it were lost (the shop's request of 28/12/2026)."""
        # "No reply" is in the language of whoever wrote it.
        no_reply = {self.with_context(lang=code).env._("No reply") for code, _name in self.env['res.lang'].get_installed()}
        texts = [WHO_AND_WHEN.sub(r'\1', html2plaintext(body)) for body in self._wo_comments().mapped('body')]
        return '\n'.join(dict.fromkeys(text for text in texts if text and text.partition(':')[0] not in no_reply))

    @api.model
    def _wo_create(self, partner, summary, next_at, waiting_on):
        """Create an opportunity card for the customer (spec 5.5, 7.2)."""
        lines = [line.strip() for line in (summary or '').splitlines() if line.strip()]
        name = lines[0] if lines else _("Follow-up – %s") % (partner.phone or partner.name)
        lead = self.create({
            'name': name,
            'type': 'opportunity',
            'partner_id': partner.id,
            'next_followup_at': next_at,
            'waiting_on': waiting_on,
            'no_reply_count': 0,
        })
        if summary:
            lead._wo_add_summary(summary, next_at, waiting_on)
        return lead
