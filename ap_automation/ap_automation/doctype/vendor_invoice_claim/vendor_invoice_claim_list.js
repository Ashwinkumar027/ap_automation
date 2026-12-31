// Copyright (c) 2026, Quanti and contributors
// Vendor Invoice Claim List View — Real-time Status Indicators & 1-Click Quick Filter Chips

frappe.listview_settings["Vendor Invoice Claim"] = {
    has_indicator_for_draft: true,
    add_fields: [
        "status",
        "invoice_type",
        "company",
        "vendor",
        "vendor_name",
        "tax_invoice_number",
        "total_invoice_amount",
        "net_payable_amount",
        "match_status",
        "purchase_order",
        "docstatus"
    ],

    onload: function (listview) {
        // Quick 1-Click Filter Chips on the List View toolbar
        // Bulk Actions for Multi-Selected Rows (10, 20, or any number of selected claims)
        listview.page.add_action_item(__('✅ Bulk Approve Selected'), function () {
            const selected = listview.get_checked_items() || [];
            if (!selected.length) {
                frappe.msgprint(__('Please tick at least one Vendor Invoice Claim row first.'));
                return;
            }
            const names = selected.map(r => r.name);
            const total_amt = selected.reduce((acc, r) => acc + flt(r.net_payable_amount || r.total_invoice_amount || 0), 0);
            const has_l1 = selected.some(r => r.status === 'Pending Accounts Review');
            const is_accounts = frappe.session.user === 'Administrator' || frappe.user.has_role([
                'Accounts L1 Auditor', 'Accounts Director', 'AP Director', 'Accounts Manager', 'System Manager'
            ]);

            const fields = [
                {
                    fieldname: 'summary_html',
                    fieldtype: 'HTML',
                    options: `<div style="padding:10px 12px;background:#f0fdf4;border:1px solid #86efac;border-radius:8px;margin-bottom:8px;">
                        <b>Selected Claims:</b> ${names.length} &nbsp;|&nbsp; <b>Combined Payable:</b> ₹${total_amt.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
                    </div>`
                },
                {
                    fieldname: 'remarks',
                    fieldtype: 'Small Text',
                    label: __('Approval Remarks (Applied to all selected claims)'),
                    default: 'Approved'
                }
            ];
            if (has_l1) {
                fields.push({
                    fieldname: 'tally_reference',
                    fieldtype: 'Data',
                    label: __('Tally / Voucher Reference (for Accounts L1 rows)'),
                    default: 'BULK-L1-' + frappe.datetime.get_today()
                });
            }
            if (is_accounts) {
                fields.push({
                    fieldname: 'add_to_batch',
                    fieldtype: 'Check',
                    label: __('📦 Also add approved claims into Weekly Vendor Payment Batch (for IDFC Excel & Bills ZIP)'),
                    default: 0
                });
            }

            const d = new frappe.ui.Dialog({
                title: __('Bulk Approve {0} Vendor Invoice Claims', [names.length]),
                fields: fields,
                primary_action_label: __('Approve {0} Claim(s)', [names.length]),
                primary_action(values) {
                    d.hide();
                    frappe.call({
                        method: 'ap_automation.ap_automation.doctype.vendor_invoice_claim.vendor_invoice_claim.bulk_approve_vendor_claims',
                        args: {
                            docnames: JSON.stringify(names),
                            remarks: values.remarks || 'Bulk Approved',
                            tally_reference: values.tally_reference || '',
                            add_to_batch: values.add_to_batch ? 1 : 0
                        },
                        freeze: true,
                        freeze_message: __('Processing bulk approval for {0} claims...', [names.length]),
                        callback(r) {
                            if (r && r.message) {
                                const res = r.message;
                                let html = `<p><b>✅ Approved:</b> ${res.approved_count} &nbsp;|&nbsp; <b>⚠️ Skipped / Failed:</b> ${res.failed_count}</p>`;
                                if (res.batches && res.batches.length) {
                                    html += '<p><b>📦 Weekly Vendor Batches Updated:</b><br>' + res.batches.map(b =>
                                        `<a href="/app/weekly-vendor-payment-batch/${encodeURIComponent(b.batch_name)}">${frappe.utils.escape_html(b.batch_name)}</a> (${frappe.utils.escape_html(b.company)} — ${b.added} added)`
                                    ).join('<br>') + '</p>';
                                }
                                if (res.failed && res.failed.length) {
                                    html += '<div style="max-height:180px;overflow-y:auto;margin-top:8px;padding:8px;background:#fef2f2;border:1px solid #fecaca;border-radius:6px;font-size:12px;">' +
                                        res.failed.map(f => `<div><b>${frappe.utils.escape_html(f.name)}:</b> ${frappe.utils.escape_html(f.reason)}</div>`).join('') +
                                        '</div>';
                                }
                                frappe.msgprint({ title: __('Bulk Approval Result'), message: html, indicator: res.failed_count ? 'orange' : 'green' });
                                listview.refresh();
                            }
                        }
                    });
                }
            });
            d.show();
        });

        listview.page.add_action_item(__('📦 Add Selected to Weekly Vendor Batch'), function () {
            const selected = listview.get_checked_items() || [];
            if (!selected.length) {
                frappe.msgprint(__('Please tick at least one Vendor Invoice Claim row first.'));
                return;
            }
            const names = selected.map(r => r.name);
            frappe.call({
                method: 'ap_automation.services.weekly_vendor_batch_service.add_selected_claims_to_weekly_vendor_batch',
                args: { docnames: JSON.stringify(names) },
                freeze: true,
                freeze_message: __('Adding {0} claims to Weekly Vendor Payment Batch...', [names.length]),
                callback(r) {
                    if (r && r.message) {
                        const res = r.message;
                        let html = '';
                        if (res.batches && res.batches.length) {
                            html += '<p><b>✅ Added to Weekly Vendor Payment Batch:</b><br>' + res.batches.map(b =>
                                `<a href="/app/weekly-vendor-payment-batch/${encodeURIComponent(b.batch_name)}"><b>${frappe.utils.escape_html(b.batch_name)}</b></a> — ${frappe.utils.escape_html(b.company)} (${b.added} claim(s))`
                            ).join('<br>') + '</p>';
                        }
                        if (res.skipped && res.skipped.length) {
                            html += '<p style="color:#b45309;"><b>Skipped:</b><br>' + res.skipped.map(sk =>
                                `${frappe.utils.escape_html(sk.name)}: ${frappe.utils.escape_html(sk.reason)}`
                            ).join('<br>') + '</p>';
                        }
                        frappe.msgprint({ title: __('Weekly Vendor Batch Updated'), message: html || __('Done.'), indicator: 'green' });
                        listview.refresh();
                    }
                }
            });
        });

        listview.page.add_inner_button(__('All Claims'), function () {
            listview.filter_area.clear();
        }, __('Quick Filters'));

        listview.page.add_inner_button(__('Needs Review'), function () {
            listview.filter_area.clear();
            listview.filter_area.add([['Vendor Invoice Claim', 'status', '=', 'Pending Accounts Review']]);
        }, __('Quick Filters'));

        listview.page.add_inner_button(__('Approved for Payment'), function () {
            listview.filter_area.clear();
            listview.filter_area.add([['Vendor Invoice Claim', 'status', '=', 'Approved for Payment']]);
        }, __('Quick Filters'));

        listview.page.add_inner_button(__('Contested / Disputed'), function () {
            listview.filter_area.clear();
            listview.filter_area.add([['Vendor Invoice Claim', 'status', '=', 'Disputed']]);
        }, __('Quick Filters'));

        listview.page.add_inner_button(__('Paid (UTR Stamped)'), function () {
            listview.filter_area.clear();
            listview.filter_area.add([['Vendor Invoice Claim', 'status', '=', 'Paid']]);
        }, __('Quick Filters'));
    },

    get_indicator: function (doc) {
        const status = doc.status || "Draft";

        if (status === "Approved for Payment") {
            return [__("Approved for Payment"), "green", "status,=,Approved for Payment"];
        } else if (status === "Pending Manager Approval") {
            return [__("Pending Manager Approval"), "blue", "status,=,Pending Manager Approval"];
        } else if (status === "Pending Director Approval") {
            return [__("Pending Director Approval"), "darkred", "status,=,Pending Director Approval"];
        } else if (status === "Pending Accounts Review") {
            return [__("Pending Accounts Review (L1)"), "orange", "status,=,Pending Accounts Review"];
        } else if (status === "Pending Accounts L2 Approval") {
            return [__("Pending Accounts L2 Approval"), "cyan", "status,=,Pending Accounts L2 Approval"];
        } else if (status === "Disputed") {
            return [__("Disputed"), "red", "status,=,Disputed"];
        } else if (status === "Queued in Batch") {
            return [__("Queued in Batch"), "blue", "status,=,Queued in Batch"];
        } else if (status === "Paid") {
            return [__("Paid"), "darkgreen", "status,=,Paid"];
        } else if (status === "Draft") {
            return [__("Draft"), "grey", "status,=,Draft"];
        }
        return [__(status), "grey", "status,=," + status];
    }
};
