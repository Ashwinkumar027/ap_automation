function fetch_source_details(frm, source_type, source_name) {
    if (!source_name) return;
    frappe.call({
        method: "ap_automation.ap_automation.doctype.internal_spend_utilization.internal_spend_utilization.get_source_utilization_details",
        args: { source_type: source_type, source_name: source_name },
        callback: function(r) {
            if (r.message) {
                let d = r.message;
                if (d.company) frm.set_value("company", d.company);
                if (d.department) frm.set_value("department", d.department);
                if (d.vendor) frm.set_value("vendor", d.vendor);
                if (d.total_amount) frm.set_value("total_amount", d.total_amount);
                if (d.item_or_service_name) frm.set_value("item_or_service_name", d.item_or_service_name);
                if (d.total_qty) frm.set_value("total_qty", d.total_qty);
            }
        }
    });
}

frappe.ui.form.on("Internal Spend Utilization", {
    refresh: function(frm) {
        if (!frm.is_new() && frm.doc.utilization_type === "Physical Item / Asset") {
            let rem = flt(frm.doc.remaining_qty);
            let color = rem > 0 ? "orange" : "green";
            frm.page.set_indicator(rem > 0 ? `${rem} Pending / In Stock` : "Fully Distributed", color);
        }
    },
    purchase_order: function(frm) {
        fetch_source_details(frm, "AP Purchase Order", frm.doc.purchase_order);
    },
    vendor_invoice_claim: function(frm) {
        fetch_source_details(frm, "Vendor Invoice Claim", frm.doc.vendor_invoice_claim);
    }
});
