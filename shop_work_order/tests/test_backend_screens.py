# Part of the shop_work_order module. See work-orders-module-spec.md.
from datetime import timedelta

from odoo import fields
from odoo.tests import HttpCase, tagged

OPEN_EVERY_MENU = """
    const until = (what, find) => new Promise((resolve, reject) => {
        const end = Date.now() + 20000;
        (function poll() {
            const found = find();
            if (found) { resolve(found); }
            else if (Date.now() > end) { reject(new Error('never happened: ' + what)); }
            else { setTimeout(poll, 50); }
        })();
    });
    (async () => {
        const { menu, action } = odoo.__WOWL_DEBUG__.root.env.services;
        const screens = (item) => item.childrenTree.length ? item.childrenTree.flatMap(screens) : [item];
        const app = menu.getApps().find((item) => item.xmlid === 'shop_work_order.menu_shop_work_root');
        const opened = [];
        const error = () => document.querySelector('.o_error_dialog, .o_dialog .modal-body');
        for (const item of screens(menu.getMenuAsTree(app.id))) {
            action.doAction(item.actionID, { clearBreadcrumbs: true }).catch(() => {});
            // When a screen crashes Odoo puts the previous one back, so the action on screen is compared too.
            // Today's List is a server action: the action it returns has no id.
            const shown = () => {
                const current = action.currentController?.action;
                return current && (current.id === item.actionID || current.res_model === 'shop.work.todays.line')
                    && document.querySelector('.o_action_manager .o_view_controller');
            };
            await until(item.xmlid, () => error() || shown());
            await new Promise((resolve) => setTimeout(resolve, 1000));  // a screen can appear and crash after that
            if (error()) { throw new Error(item.xmlid + ' does not open: ' + error().textContent); }
            opened.push(item.xmlid.split('.')[1]);
        }
        const expected = %r;
        if (opened.join() !== expected.join()) { throw new Error('opened: ' + opened.join()); }
        console.log('test successful');
    })().catch((error) => console.error(error.message));
"""
SCREENS = [
    'menu_shop_work_orders', 'menu_shop_work_todays',
    'menu_shop_work_report_station', 'menu_shop_work_report_late', 'menu_shop_work_report_lost',
    'menu_shop_work_report_converted', 'menu_shop_work_report_revisions',
    'menu_shop_work_stations', 'menu_shop_work_routes', 'menu_shop_work_devices', 'menu_shop_work_locations',
    'menu_shop_work_settings',
]


@tagged('post_install', '-at_install')
class TestBackendScreens(HttpCase):
    """The manager's screens, opened in a browser. A view can be valid for the server and still crash there."""

    def setUp(self):
        super().setUp()
        self.partner = self.env['res.partner'].create({'name': 'Test customer', 'phone': '0551234567'})
        self.order = self.env['shop.work.order'].create({
            'partner_id': self.partner.id, 'pickup_datetime': fields.Datetime.now() - timedelta(hours=1),
        })

    def _user(self, login, *groups):
        return self.env['res.users'].create({
            'name': login, 'login': login, 'password': login, 'email': '%s@example.com' % login,
            'groups_id': [(6, 0, [self.env.ref(group).id for group in groups])],
        })

    def _load(self, login, path):
        """The first page after a start takes longer than the browser waits, so it is loaded once before."""
        self.authenticate(login, login)
        self.url_open(path, timeout=300)

    def _open_every_menu(self, login, expected):
        self._load(login, '/odoo')
        self.browser_js('/odoo', OPEN_EVERY_MENU % expected, login=login, timeout=240,
                        ready="!!document.querySelector('.o_web_client .o_navbar, .o_home_menu')")

    def test_owner_opens_every_screen(self):
        self._user('wo_owner', 'base.group_system', 'point_of_sale.group_pos_manager', 'sales_team.group_sale_manager')
        self._open_every_menu('wo_owner', SCREENS)

    def test_pos_manager_sees_only_screens_that_open(self):
        """Without Settings and CRM rights, Odoo leaves the screens that need them out of the menu."""
        self._user('wo_pos_manager', 'point_of_sale.group_pos_manager')
        hidden = {'menu_shop_work_settings', 'menu_shop_work_report_lost', 'menu_shop_work_report_converted'}
        self._open_every_menu('wo_pos_manager', [name for name in SCREENS if name not in hidden])

    def test_tour_settings_are_saved(self):
        self._user('wo_owner', 'base.group_system', 'point_of_sale.group_pos_manager')
        self._load('wo_owner', '/odoo')
        self.start_tour('/odoo/action-shop_work_order.action_shop_work_settings', 'shop_work_order_settings',
                        login='wo_owner', timeout=120)
        self.assertEqual(
            self.env['ir.config_parameter'].sudo().get_param('shop_work_order.handover_times'), '16:45, 21:30')

    def test_tour_todays_list_opens_the_order(self):
        """The list names the problem in words, and a click opens the order itself."""
        self._user('wo_pos_manager', 'point_of_sale.group_pos_manager')
        self._load('wo_pos_manager', '/odoo')
        self.start_tour('/odoo/action-shop_work_order.action_shop_work_todays_list', 'shop_work_order_todays_list',
                        login='wo_pos_manager', timeout=120)

    def test_urgent_orders_stand_out(self):
        """The shop's request of 29/12/2026: in the list, on the cards and in the order itself; not when it is done."""
        self.env['shop.work.order'].search([]).urgent = False  # the suite also runs on a copy of a working shop
        self.order.urgent = True
        self.env['shop.work.order'].create({
            'partner_id': self.env['res.partner'].create({'name': 'Test finished'}).id, 'state': 'done', 'urgent': True,
            'pickup_datetime': fields.Datetime.now() - timedelta(hours=2),
        })
        self._user('wo_pos_manager', 'point_of_sale.group_pos_manager')
        self._load('wo_pos_manager', '/odoo')
        self.browser_js('/odoo/action-shop_work_order.action_shop_work_order', """
            const until = (what, find) => new Promise((resolve, reject) => {
                const end = Date.now() + 20000;
                (function poll() {
                    const found = find();
                    if (found) { resolve(found); }
                    else if (Date.now() > end) { reject(new Error('never happened: ' + what)); }
                    else { setTimeout(poll, 50); }
                })();
            });
            const all = (selector, root = document) => [...root.querySelectorAll(selector)];
            const check = (what, ok) => { if (!ok) { throw new Error('wrong: ' + what); } };
            const red = (node) => {
                const [r, g, b] = getComputedStyle(node).backgroundColor.match(/\\d+/g).map(Number);
                return r > 180 && g < 90 && b < 90;
            };
            const marked = (parts) => all(parts).filter((part) => all('.text-bg-danger', part).some(
                (mark) => mark.textContent.trim() === 'Urgent' && red(mark)));
            (async () => {
                all('.o_facet_remove')[0].click();  // finished orders too
                await until('the list', () => all('.o_data_row').some((row) => row.textContent.includes('Test finished')));
                check('one line', marked('.o_data_row').length === 1);
                check('of the order', marked('.o_data_row')[0].textContent.includes('Test customer'));
                all('.o_switch_view.o_kanban')[0].click();
                await until('the cards', () => all('.o_kanban_record:not(.o_kanban_ghost)').length);
                check('one card', marked('.o_kanban_record').length === 1);
                const card = marked('.o_kanban_record')[0];
                check('of the order', card.textContent.includes('Test customer'));
                card.click();
                const ribbon = await until('the order', () => all('.o_form_view .ribbon span')[0]);
                check('the ribbon', ribbon.textContent.trim() === 'Urgent' && red(ribbon));
                console.log('test successful');
            })().catch((error) => console.error(error.message));
        """, login='wo_pos_manager', timeout=120, ready="!!document.querySelector('.o_data_row')")
