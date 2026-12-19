/* Tours of the manager's screens, run by tests/test_backend_screens.py. */
import { registry } from "@web/core/registry";

const HANDOVER = `.o_setting_container .o_field_widget[name="wo_handover_times"] input`;

registry.category("web_tour.tours").add("shop_work_order_settings", {
    test: true,
    steps: () => [
        { trigger: `.o_setting_container .o_field_widget[name="wo_shop_calendar_id"] input:value("Shop Hours")` },
        { trigger: HANDOVER, run: "edit 16:45, 21:30" },
        { trigger: ".o_form_button_save", run: "click", expectUnloadPage: true },
        { trigger: `${HANDOVER}:value("16:45, 21:30")` },
    ],
});

registry.category("web_tour.tours").add("shop_work_order_todays_list", {
    test: true,
    steps: () => [
        { trigger: `.o_list_view:contains("Late work order"):not(:contains("late_orders"))` },
        { trigger: `.o_data_row:contains("Test customer") .o_data_cell`, run: "click" },
        { trigger: `.o_form_view .o_field_widget[name="partner_id"] input:value("Test customer")` },
    ],
});
