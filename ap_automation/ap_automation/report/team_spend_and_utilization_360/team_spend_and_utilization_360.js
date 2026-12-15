frappe.query_reports["Team Spend and Utilization 360"] = {
    filters: [
        { fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company" },
        { fieldname: "department", label: __("Department / Team"), fieldtype: "Link", options: "Department" },
        { fieldname: "utilization_type", label: __("Utilization Type"), fieldtype: "Select", options: "\nPhysical Item / Asset\nFacility / Maintenance Service\nHotel / Travel / Event\nSoftware / License" },
        { fieldname: "vendor", label: __("Vendor"), fieldtype: "Link", options: "Supplier" },
        { fieldname: "purchase_order", label: __("AP Purchase Order"), fieldtype: "Link", options: "AP Purchase Order" },
        { fieldname: "vendor_invoice_claim", label: __("Vendor Invoice Claim"), fieldtype: "Link", options: "Vendor Invoice Claim" },
        { fieldname: "from_date", label: __("From Date"), fieldtype: "Date" },
        { fieldname: "to_date", label: __("To Date"), fieldtype: "Date" }
    ]
};
