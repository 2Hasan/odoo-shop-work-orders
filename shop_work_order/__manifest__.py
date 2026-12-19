# Part of the shop_work_order module. See work-orders-module-spec.md.
{
    'name': 'Shop Work Orders',
    'version': '18.0.1.3.0',
    'license': 'LGPL-3',
    'category': 'Sales/Point of Sale',
    'summary': 'Work orders, customer follow-ups and workshop stations for custom orders',
    # Without a description Odoo reads README.md as reStructuredText and logs formatting errors.
    'description': 'Installation and settings: see README.md in the module folder.',
    'depends': ['base', 'mail', 'resource', 'crm', 'sale', 'account', 'point_of_sale'],
    'data': [
        'security/security.xml',
        'security/ir.model.access.csv',
        'data/sequence.xml',
        'data/shop_hours_calendar.xml',
        'data/lost_reason_data.xml',
        'data/station_data.xml',
        'data/location_data.xml',
        'data/cron.xml',
        'views/work_order_views.xml',
        'views/config_views.xml',
        'views/report_views.xml',
        'wizard/create_work_order_views.xml',
        'views/sale_invoice_views.xml',
        'views/station_page.xml',
        'views/menus.xml',
    ],
    'assets': {
        'point_of_sale._assets_pos': [
            'shop_work_order/static/src/pos/**/*',
        ],
        'web.assets_tests': [
            'shop_work_order/static/tests/tours/**/*',
        ],
    },
    'uninstall_hook': 'uninstall_hook',
    'installable': True,
    'application': False,
}
