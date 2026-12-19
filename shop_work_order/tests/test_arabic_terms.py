# Part of the shop_work_order module. See work-orders-module-spec.md.
import re

from odoo.tests import TransactionCase, tagged
from odoo.tools.misc import file_path

# one entry per translation in i18n/ar.po: msgid and msgstr on single lines (as dev/i18n/build_ar_po.py writes them)
PO_ENTRY = re.compile(r'^msgid "(.+)"\nmsgstr "(.*)"$', re.MULTILINE)


@tagged('post_install', '-at_install')
class TestArabicTerms(TransactionCase):

    def setUp(self):
        super().setUp()
        self.env['res.lang']._activate_lang('ar_001')  # the language must be active to be used (spec 15.1)
        path = file_path('shop_work_order/i18n/ar.po')
        with open(path, encoding='utf-8') as handle:
            self.po = dict(PO_ENTRY.findall(handle.read()))

    def test_arabic_terms(self):
        # spec 15.2: the Arabic terms are fixed. Python strings are translated by the server;
        # POS button labels are JavaScript strings, so their terms are read from ar.po.
        env = self.env(context=dict(self.env.context, lang='ar_001'))
        self.assertEqual(env._('Work Order'), 'أمر عمل')
        self.assertEqual(self.po['Sample Work Order'], 'أمر عمل لعيّنة')
        self.assertEqual(self.po['Needs Action'], 'يتطلب إجراء')

    def test_every_entry_translated(self):
        # spec 12, criterion 47: no untranslated entry
        self.assertGreater(len(self.po), 400)
        self.assertEqual([msgid for msgid, msgstr in self.po.items() if not msgstr], [])

    def test_default_records_have_arabic_names(self):
        # spec 15.1: stations, locations and lost reasons ship with Arabic names
        self.env.ref('base.module_shop_work_order')._update_translations(['ar_001'])
        names = {
            'station_printing': 'الطباعة',
            'station_gluing': 'اللصق والتجميع',
            'location_shelf_1': 'الرف 1',
            'lost_reason_competitor': 'توجّه إلى منافس',
        }
        for xmlid, name in names.items():
            record = self.env.ref('shop_work_order.%s' % xmlid).with_context(lang='ar_001')
            self.assertEqual(record.name, name)
