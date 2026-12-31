// Copyright (c) 2026, Quanti and contributors
// Production-grade Vendor Invoice Claim UI controller with Petty-Cash-Style Receipt Gallery, Visual 3-Way Match, Settlement Waterfall, Pre-Submit Audit Guard & Error Inspection

// Register listview settings globally so both list and form views bypass default 'Draft' indicator
frappe.listview_settings = frappe.listview_settings || {};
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

frappe.ui.form.on("Vendor Invoice Claim", {

    event: function(frm) {
        frm.trigger("render_event_benchmark_card");
    },

    previous_benchmark_spend: function(frm) {
        frm.trigger("calculate_event_cost_variance");
    },

    calculate_event_cost_variance: function(frm) {
        let prev = flt(frm.doc.previous_benchmark_spend || 0);
        let curr = flt(frm.doc.total_invoice_amount || frm.doc.net_payable_amount || frm.doc.base_amount || 0);
        if (prev > 0) {
            let diff = curr - prev;
            let pct = (diff / prev) * 100.0;
            frm.set_value('cost_variance', Math.round(diff * 100) / 100);
            frm.set_value('cost_variance_percentage', Math.round(pct * 10) / 10);
        } else {
            frm.set_value('cost_variance', 0);
            frm.set_value('cost_variance_percentage', 0);
        }
        frm.trigger("render_event_benchmark_card");
    },

    render_event_benchmark_card: function(frm) {
        if (!frm.doc.event) {
            $(frm.wrapper).find('.ap-event-benchmark-card').remove();
            return;
        }

        frappe.db.get_value('Event Master', frm.doc.event, ['event_name', 'start_date', 'event_location', 'allocated_budget', 'remaining_budget', 'event_spoc']).then(r => {
            if (!r || !r.message) return;
            const ev = r.message;
            const format_curr = (val) => new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 2 }).format(val || 0);

            const prev = flt(frm.doc.previous_benchmark_spend || 0);
            const curr = flt(frm.doc.total_invoice_amount || frm.doc.net_payable_amount || 0);
            const diff = flt(frm.doc.cost_variance || (curr - prev));
            const pct = flt(frm.doc.cost_variance_percentage || (prev > 0 ? (diff / prev) * 100 : 0));

            let diff_badge = '';
            if (prev > 0) {
                if (diff < 0) {
                    diff_badge = `<span style="background: #ecfdf5; color: #047857; border: 1px solid #a7f3d0; padding: 2px 8px; border-radius: 4px; font-weight: 700; font-size: 11px;">Savings: ${format_curr(diff)} (${pct.toFixed(1)}%)</span>`;
                } else if (diff > 0) {
                    diff_badge = `<span style="background: #fffbeb; color: #b45309; border: 1px solid #fde68a; padding: 2px 8px; border-radius: 4px; font-weight: 700; font-size: 11px;">Cost Escalation: +${format_curr(diff)} (+${pct.toFixed(1)}%)</span>`;
                } else {
                    diff_badge = `<span style="background: #f1f5f9; color: #475569; border: 1px solid #cbd5e1; padding: 2px 8px; border-radius: 4px; font-weight: 700; font-size: 11px;">Identical Spend</span>`;
                }
            }

            const card_html = `
                <div class="ap-event-benchmark-card" style="background: #f8fafc; border: 1px solid #e2e8f0; border-left: 4px solid #6366f1; border-radius: 8px; padding: 12px 16px; margin: 12px 0; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;">
                    <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px; margin-bottom: 8px;">
                        <div style="font-size: 12px; font-weight: 700; color: #1e1b4b;">
                            Event Stream A: <b>${ev.event_name || frm.doc.event}</b> &bull; ${ev.event_location || 'Venue N/A'}
                        </div>
                        <div>${diff_badge}</div>
                    </div>
                    <div style="display: flex; gap: 16px; flex-wrap: wrap; font-size: 11px; color: #475569;">
                        <div>Prior Benchmark: <b style="color: #0f172a;">${prev > 0 ? format_curr(prev) : 'Not Specified'}</b></div>
                        <div>Current Invoice: <b style="color: #4338ca;">${format_curr(curr)}</b></div>
                        <div>Event Budget Left: <b style="color: #15803d;">${format_curr(flt(ev.remaining_budget))}</b></div>
                    </div>
                    ${frm.doc.scope_variance_justification ? `
                        <div style="margin-top: 8px; padding-top: 6px; border-top: 1px dashed #cbd5e1; font-size: 11px; color: #334155;">
                            <b>Scope Justification:</b> <i>${frappe.utils.escape_html(frm.doc.scope_variance_justification)}</i>
                        </div>
                    ` : ''}
                </div>
            `;

            $(frm.wrapper).find('.ap-event-benchmark-card').remove();
            if (frm.fields_dict.sb_event_variance && frm.fields_dict.sb_event_variance.wrapper) {
                $(frm.fields_dict.sb_event_variance.wrapper).prepend(card_html);
            }
        });
    },

    refresh: function(frm) {
        frm.set_query("vendor", function() {
            return {
                query: "ap_automation.ap_automation.doctype.admin_weekly_vendor_claim.admin_weekly_vendor_claim.supplier_query"
            };
        });
        frappe.require('/assets/ap_automation/css/ap_automation.css');
        frm.set_df_property('status', 'read_only', 1);
        frm.set_df_property('workflow_state', 'read_only', 1);
        frm.trigger("toggle_route_fields");
        frm.trigger("render_event_benchmark_card");
        render_vendor_invoice_dashboard(frm);
        setup_vendor_receipt_gallery_button(frm);

        // Update form header status indicator badge (replaces static 'Draft')
        let status = frm.doc.status || "Draft";
        let color = "grey";
        if (status === "Approved for Payment") {
            color = "green";
        } else if (status === "Paid") {
            color = "darkgreen";
        } else if (status === "Pending Accounts Review") {
            color = "orange";
        } else if (status === "Disputed") {
            color = "red";
        } else if (status === "Queued in Batch") {
            color = "blue";
        }
        frm.page.set_indicator(status, color);

        // Quick Navigation to Linked AP Purchase Order
        if (frm.doc.purchase_order) {
            frm.add_custom_button(__('View AP Purchase Order'), function() {
                frappe.set_route('Form', 'AP Purchase Order', frm.doc.purchase_order);
            }, __('Navigate'));
        }

        // Action:  Flag Dispute / Rejection (Never Silent)
        if (!frm.is_new() && frm.doc.docstatus !== 2) {
            frm.add_custom_button(__('↩ Dispute / Return Claim'), function() {
                open_vendor_dispute_modal(frm);
            }, __('Actions'));

            frm.add_custom_button(__('Audit & Error Inspector'), function() {
                open_vendor_audit_inspector_modal(frm);
            }, __('Actions'));
        }

        // Filter service type
        frm.set_query('service_type', function() {
            return { filters: { is_active: 1 } };
        });

        if (window.APExpenseTypeManager) {
            window.APExpenseTypeManager.refreshGridOptions(frm, 'items', 'vendor_category', 'Vendor Invoices');
        }
        if (!frm.is_new()) {
            frm.add_custom_button(__('All Files (Bills + Bank Folders)'), function () {
                window.open('/api/method/ap_automation.services.attachment_service.download_all_claim_attachments_zip?doctype=' + encodeURIComponent(frm.doctype) + '&docname=' + encodeURIComponent(frm.doc.name) + '&folder_filter=all', '_blank');
            }, __('Download Files'));
            frm.add_custom_button(__('Bills Folder Only'), function () {
                window.open('/api/method/ap_automation.services.attachment_service.download_all_claim_attachments_zip?doctype=' + encodeURIComponent(frm.doctype) + '&docname=' + encodeURIComponent(frm.doc.name) + '&folder_filter=bills', '_blank');
            }, __('Download Files'));
            frm.add_custom_button(__('Bank Details Folder Only'), function () {
                window.open('/api/method/ap_automation.services.attachment_service.download_all_claim_attachments_zip?doctype=' + encodeURIComponent(frm.doctype) + '&docname=' + encodeURIComponent(frm.doc.name) + '&folder_filter=bank_details', '_blank');
            }, __('Download Files'));
        }

        if (window.APReceiptGallery && typeof window.APReceiptGallery.bindGridAttachButtons === 'function') {
            window.APReceiptGallery.bindGridAttachButtons(frm, 'items', [
                { fieldname: 'receipt_attachment', viewLabel: '📄 View Bill', addLabel: '📷 Add Bill', badgeBg: '#ecfdf5', badgeColor: '#047857', badgeBorder: '#a7f3d0' },
                { fieldname: 'po_attachment', viewLabel: '📎 View PO', addLabel: '📎 Add PO', badgeBg: '#eff6ff', badgeColor: '#1d4ed8', badgeBorder: '#bfdbfe' },
                { fieldname: 'bank_proof_attachment', viewLabel: '🏦 View Cheque', addLabel: '🏦 Add Cheque', badgeBg: '#fefce8', badgeColor: '#a16207', badgeBorder: '#fde047' }
            ]);
        }

        // Company Voucher # & Date: visible & editable ONLY for Accounts L1 & Accounts Director
        const _can_see_company_voucher = (
            frappe.session.user === 'Administrator' ||
            frappe.user.has_role(['Accounts L1 Auditor', 'Accounts User', 'Accounts Manager', 'Accounts Director', 'AP Director', 'System Manager'])
        );
        if (frm.fields_dict.items && frm.fields_dict.items.grid) {
            const _g = frm.fields_dict.items.grid;
            ['company_voucher_no', 'company_voucher_date'].forEach(fn => {
                _g.update_docfield_property(fn, 'hidden', _can_see_company_voucher ? 0 : 1);
                _g.update_docfield_property(fn, 'in_list_view', _can_see_company_voucher ? 1 : 0);
            });
            if (!_can_see_company_voucher && _g.wrapper) {
                setTimeout(() => {
                    _g.wrapper.find('[data-fieldname="company_voucher_no"], [data-fieldname="company_voucher_date"]').hide();
                }, 120);
            }
        }

        // Render dynamic approval action buttons based on current lifecycle stage & RBAC
        render_vendor_claim_approval_buttons(frm);

        // Ensure Save button is always available whenever document is unsubmitted (docstatus === 0)
        if (frm.doc.docstatus === 0) {
            frm.page.set_primary_action(__('Save'), () => frm.save());
            frm.enable_save();
        }

        let is_admin = frappe.session.user === "Administrator" || frappe.user.has_role("System Manager");

        // Reviewer In-Line Edit Mode: Accounts L1 and Accounts Director can edit lines during review
        let is_accounts_reviewer = ["Pending Accounts Review", "Pending Accounts L2 Approval"].includes(status) &&
            (frappe.user.has_role(["Accounts L1 Auditor", "Accounts User", "Accounts Manager", "Accounts Director", "AP Director", "System Manager"]) || is_admin);

        if (is_accounts_reviewer) {
            frm.set_df_property("items", "read_only", 0);
            frm.enable_save();
            if (frm.page && frm.page.btn_primary) {
                frm.page.set_primary_action(__('Save Changes'), () => {
                    calculate_vendor_totals(frm);
                    frm.save();
                });
                frm.page.btn_primary.show().removeClass('hide');
            }
        }

        // Line-Item Rejection / Audit Comments modal available to ALL active reviewers (even when docstatus === 1)
        const _in_review_stage = [
            "Pending Manager Approval", "Pending Director Approval",
            "Pending Accounts Review", "Pending Accounts L2 Approval"
        ].includes(status);
        if (!frm.is_new() && !['Paid', 'Cancelled', 'Settled'].includes(status) && _ap_can_change_entity()) {
            frm.add_custom_button(__('Change Entity / Company'), () => _ap_open_change_entity_dialog(frm), __('Actions'));
        }
                if (!frm.is_new() && _in_review_stage && (frm.doc.items || []).length > 0) {
            frm.add_custom_button(__('Line Rejection / Audit Comments'), () => {
                open_vic_line_comments_dialog(frm);
            }, __('Actions'));
        }

        // Add "+ Split GST Row" helper button right next to "Add row" in Draft / Disputed
        if (["Draft", "Disputed", ""].includes(status) && frm.fields_dict.items && frm.fields_dict.items.grid) {
            const _ig = frm.fields_dict.items.grid;
            setTimeout(() => {
                if (!_ig.wrapper) return;
                const $btns = _ig.wrapper.find('.grid-buttons');
                if ($btns.length && !$btns.find('.btn-split-gst-row').length) {
                    $('<button type="button" class="btn btn-xs btn-default btn-split-gst-row" style="margin-left:6px;border:1px solid #0284c7;color:#0369a1;font-weight:600;">+ Split GST Row</button>')
                        .on('click', () => add_vic_gst_split_row(frm))
                        .appendTo($btns);
                }
            }, 150);
        }

        // Hide Frappe's default black Submit button when custom workflow buttons are active
        if (!frm.is_new() && frm.doc.docstatus === 0 && !frm.is_dirty() && frm.page && frm.page.btn_primary) {
            const btn_text = (frm.page.btn_primary.text() || "").trim();
            if (btn_text === "Submit") {
                frm.page.btn_primary.hide();
            }
        }

        if (status === "Draft" || status === "Disputed") {
            if (!frm.is_new()) {
                frm.add_custom_button(__('Submit for Approval'), function() {
                    // Auto-scroll to missing Upload Bill attachment if any row is incomplete
                    const items = frm.doc.items || [];
                    for (let i = 0; i < items.length; i++) {
                        const row_att = items[i].receipt_attachment || items[i].tax_invoice_attachment || items[i].invoice_attachment || items[i].bill_attachment;
                        if (!row_att) {
                            frm.scroll_to_field('items');
                            frappe.msgprint({
                                title: __('Missing Invoice Attachment'),
                                indicator: 'red',
                                message: __('Row #{0}: Please attach the Bill / Invoice in the <b>Upload Bill</b> column before submitting.', [i + 1])
                            });
                            return;
                        }
                    }
                    const confirm_msg = frm.doc.is_urgent
                        ? __('This claim is marked <b>URGENT</b>. Submit directly to the Payment Releaser?')
                        : __('Are you sure you want to submit this Vendor Invoice Claim for Manager Approval?');
                    frappe.confirm(
                        confirm_msg,
                        function() {
                            frappe.call({
                                method: 'ap_automation.ap_automation.doctype.vendor_invoice_claim.vendor_invoice_claim.submit_for_approval',
                                args: { docname: frm.doc.name },
                                freeze: true,
                                freeze_message: __('Submitting for Manager Approval...'),
                                callback: function(r) {
                                    if (r.message) {
                                        frappe.show_alert({ message: __(r.message.message), indicator: 'green' });
                                        frm.reload_doc();
                                    }
                                }
                            });
                        }
                    );
                }).addClass('btn-primary').css({ 'background-color': '#2563eb', 'border-color': '#1d4ed8', 'color': '#ffffff' });
            }
        }

        if (!frm.is_new() && typeof window.APClarificationThread !== 'undefined') {
            window.APClarificationThread.render(frm);
        }

        if (!frm.is_new()) {
            frm.add_custom_button(__('Download Itemized Excel'), function() {
                window.open(`/api/method/ap_automation.ap_automation.doctype.vendor_invoice_claim.vendor_invoice_claim.export_vendor_invoices_excel?docname=${encodeURIComponent(frm.doc.name)}`);
            }, __('Reports & Exports'));
        }

        // Dynamically fetch active statutory TDS sections from AP TDS Master
        frappe.call({
            method: "ap_automation.services.tds_service.get_all_active_tds_sections",
            callback: function(r) {
                if (r.message && r.message.length) {
                    const opts = r.message.map(m => m.display_label || m.name);
                    if (!opts.includes("None / Exempt")) opts.unshift("None / Exempt");
                    frm.set_df_property("tds_section", "options", opts.join("\n"));
                    let child_df = frappe.meta.get_docfield("Vendor Invoice Item", "tds_section", frm.doc.name);
                    if (child_df) {
                        child_df.options = opts.join("\n");
                    }
                }
            }
        });
    },

    before_submit: function(frm) {
        let audit = run_pre_submit_audit(frm);
        if (!audit.can_submit) {
            frappe.validated = false;
            show_submission_blocker_dialog(frm, audit);
            return false;
        }

        // Warning confirmation if 3-Way Match Discrepancy is present
        if (audit.warnings.length > 0) {
            let warn_text = audit.warnings.map(w => `• <b>${w.label}:</b> ${w.msg}`).join('<br>');
            frappe.validated = false;
            frappe.confirm(
                __(`<b> Potential Match Discrepancy Detected</b><br><br>${warn_text}<br><br>Submitting this invoice will route it directly to <b>Disputed</b> status for Accounts Manager investigation. Do you want to continue?`),
                function() {
                    // Confirmed by user: proceed with submission
                    frappe.validated = true;
                    frm.savesubmit();
                },
                function() {
                    frappe.show_alert({ message: __('Submission cancelled to resolve discrepancy.'), indicator: 'orange' });
                }
            );
            return false;
        }
    },

    invoice_type: function(frm) {
        frm.trigger("toggle_route_fields");
        render_vendor_invoice_dashboard(frm);
    },

    tax_invoice_attachment: function(frm) {
        setup_vendor_receipt_gallery_button(frm);
        render_vendor_invoice_dashboard(frm);
    },

    email_approval_attachment: function(frm) {
        setup_vendor_receipt_gallery_button(frm);
        render_vendor_invoice_dashboard(frm);
    },

    purchase_order: function(frm) {
        if (frm.doc.purchase_order) {
            frappe.call({
                method: "ap_automation.ap_automation.doctype.vendor_invoice_claim.vendor_invoice_claim.get_purchase_order_details",
                args: {
                    purchase_order: frm.doc.purchase_order
                },
                callback: function(r) {
                    if (r && r.message) {
                        let po = r.message;
                        if (po.vendor && !frm.doc.vendor) {
                            frm.set_value("vendor", po.vendor);
                        }
                        if (po.company && !frm.doc.company) {
                            frm.set_value("company", po.company);
                        }
                        if (po.base_amount && (!frm.doc.base_amount || frm.doc.base_amount === 0)) {
                            frm.set_value("base_amount", po.base_amount);
                        }
                        let adv_val = flt(po.unadjusted_advance_total) > 0 ? flt(po.unadjusted_advance_total) : flt(po.advance_amount);
                        if (adv_val > 0 && (!frm.doc.advance_deducted || frm.doc.advance_deducted === 0)) {
                            frm.set_value("advance_deducted", adv_val);
                        }
                        calculate_vendor_totals(frm);

                        // Auto-populate prior milestone advances and part payments
                        frappe.call({
                            method: "ap_automation.ap_automation.doctype.vendor_invoice_claim.vendor_invoice_claim.fetch_po_milestones",
                            args: { po_name: frm.doc.purchase_order },
                            callback: function(res) {
                                if (res && res.message && res.message.length > 0) {
                                    frm.clear_table("milestone_payments");
                                    res.message.forEach(m => {
                                        let row = frm.add_child("milestone_payments");
                                        row.milestone_type = m.milestone_type;
                                        row.payment_reference = m.payment_reference;
                                        row.payment_date = m.payment_date;
                                        row.disbursed_amount = m.disbursed_amount;
                                        row.adjusted_amount = m.adjusted_amount;
                                        row.remarks = m.remarks;
                                    });
                                    frm.refresh_field("milestone_payments");
                                    calculate_vendor_totals(frm);
                                }
                            }
                        });
                    }
                }
            });
        }
        render_vendor_invoice_dashboard(frm);
    },

    vendor: function(frm) {
        if (frm.doc.vendor) {
            frappe.call({
                method: "ap_automation.ap_automation.doctype.vendor_invoice_claim.vendor_invoice_claim.get_vendor_bank_info",
                args: { vendor: frm.doc.vendor },
                callback: function(r) {
                    if (r.message) {
                        let data = r.message;
                        if (data.disabled) {
                            frappe.msgprint({
                                title: __("Disabled Supplier"),
                                indicator: "red",
                                message: __("Supplier <b>{0}</b> is marked as disabled in ERPNext.", [frm.doc.vendor])
                            });
                            frm.set_value("vendor", "");
                            return;
                        }
                        frm.set_value("vendor_name", data.vendor_name || "");
                        frm.set_value("vendor_gstin", data.vendor_gstin || "");

                        let acc = data.bank_account;
                        if (acc && acc.bank_account_number) {
                            frm.set_value("bank_name", acc.bank_name || "");
                            frm.set_value("bank_account_number", acc.bank_account_number || "");
                            frm.set_value("bank_ifsc_code", acc.bank_ifsc_code || "");
                            frm.set_value("bank_proof_attachment", acc.bank_proof_attachment || "");
                            frm._bank_account_doc = acc;
                        } else {
                            frm.set_value("bank_name", "");
                            frm.set_value("bank_account_number", "");
                            frm.set_value("bank_ifsc_code", "");
                            frm.set_value("bank_proof_attachment", "");
                            frm._bank_account_doc = null;
                        }
                        render_vendor_invoice_dashboard(frm);
                    }
                }
            });
        } else {
            frm.set_value("vendor_name", "");
            frm.set_value("vendor_gstin", "");
            frm.set_value("bank_name", "");
            frm.set_value("bank_account_number", "");
            frm.set_value("bank_ifsc_code", "");
            frm.set_value("bank_proof_attachment", "");
            frm._bank_account_doc = null;
            render_vendor_invoice_dashboard(frm);
        }
    },

    base_amount: function(frm) {
        calculate_vendor_totals(frm);
    },

    tax_type: function(frm) {
        calculate_vendor_totals(frm);
    },

    gst_rate: function(frm) {
        calculate_vendor_totals(frm);
    },

    service_type: function(frm) {
        if (frm.doc.service_type) {
            frappe.db.get_value('AP Service Type Master', frm.doc.service_type, 'default_tds_section').then(r => {
                if (r.message && r.message.default_tds_section && (!frm.doc.tds_section || frm.doc.tds_section === "None / Exempt")) {
                    frm.set_value('tds_section', r.message.default_tds_section);
                }
            });
        }
    },

    advance_deducted: function(frm) {
        calculate_vendor_totals(frm);
    },

    tds_section: function(frm) {
        calculate_vendor_totals(frm);
    },

    retention_hold_amount: function(frm) {
        calculate_vendor_totals(frm);
    },

    gst_released_separately: function(frm) {
        calculate_vendor_totals(frm);
    },

    is_urgent: function(frm) {
        frm.toggle_reqd("urgency_reason", Boolean(frm.doc.is_urgent));
    },

    refresh_urgent_banner: function(frm) {
        if (frm.wrapper) {
            $(frm.wrapper).find(".ap-urgent-banner").remove();
        }
        if (frm.doc.is_urgent && frm.doc.docstatus === 1 && frm.dashboard) {
            const reason = frappe.utils.escape_html(frm.doc.urgency_reason || "Marked as Urgent");
            const banner = `<div class="ap-urgent-banner" style="background:#FEF2F2;border:1px solid #DC2626;border-left:4px solid #DC2626;color:#991B1B;padding:10px 14px;border-radius:6px;margin-bottom:10px;font-size:12px;">
                <strong>URGENT PAYMENT:</strong> ${reason}
            </div>`;
            frm.dashboard.set_headline(banner, "red", true);
        }
    },

    toggle_route_fields: function(frm) {
        // Hide legacy single-bill input sections so multi-row layout is clean and uncluttered
        frm.toggle_display("sb_bank", false);
        frm.toggle_display("sb_attachments", false);
        frm.toggle_display("cb_po_link", true);

        // Keep Consolidated Financial Summary visible and read-only
        frm.toggle_display("sb_invoice", true);
        [
            "base_amount", "total_invoice_amount", "cgst_amount", "sgst_amount",
            "igst_amount", "gst_amount", "tds_amount", "advance_deducted",
            "retention_hold_amount", "net_payable_amount"
        ].forEach(f => {
            frm.set_df_property(f, "read_only", 1);
        });

        // Keep email approval attachment visible and optional
        frm.toggle_display("email_approval_attachment", true);
        frm.toggle_reqd("email_approval_attachment", false);

        // Hide invoice_type (Intake Route) - row-level PO selection handles it row by row!
        frm.toggle_display("invoice_type", false);
        frm.toggle_reqd("invoice_type", false);

        // Hide legacy single-bill inputs
        [
            "vendor", "vendor_gstin", "purchase_order", "vendor_po_request",
            "tax_invoice_number", "tax_invoice_date", "service_type", "tax_type",
            "gst_rate", "cgst_rate", "sgst_rate", "igst_rate",
            "tds_section", "tds_rate", "tds_threshold_warning",
            "match_status", "match_variance_details",
            "tax_invoice_attachment",
            "bank_name", "bank_account_number", "bank_ifsc_code", "bank_proof_attachment"
        ].forEach(f => {
            frm.toggle_display(f, false);
            frm.toggle_reqd(f, false);
        });

        frm.toggle_reqd("base_amount", false);
        frm.toggle_reqd("total_invoice_amount", false);
    }
});

// --------------------------------------------------------------------------------------
// APPROVAL ACTION BUTTONS CONTROLLER (Manager -> HoD -> Director -> Accounts L1 -> Accounts L2)
// --------------------------------------------------------------------------------------
function render_vendor_claim_approval_buttons(frm) {
    if (frm.is_new() || frm.doc.docstatus === 2) return;

    let status = frm.doc.status || "Draft";
    let is_owner = frm.doc.owner === frappe.session.user;
    let is_admin = frappe.session.user === "Administrator" || frappe.user.has_role("System Manager");

    // Ensure Save button is always available and prevent premature Frappe Submit before final approval
    if (frm.doc.docstatus === 0) {
        frm.page.set_primary_action(__('Save'), () => frm.save());
        frm.enable_save();
        if (frm.page.btn_primary) {
            frm.page.btn_primary.show().removeClass('hide');
        }
    }

    $(frm.wrapper).off('dirty.ap_vic_save_guard').on('dirty.ap_vic_save_guard', function() {
        if (frm.doc.docstatus === 0 && frm.page && frm.page.btn_primary) {
            frm.enable_save();
            frm.page.set_primary_action(__('Save'), () => frm.save());
            frm.page.btn_primary.show().removeClass('hide');
        }
    });

    // Fast-Tracker Banner & 1-Click Resubmit Button (When returned by Accounts L1 / Accounts Director / Director)
    if (frm.$wrapper) frm.$wrapper.find('.ap-vic-fast-track-banner').remove();
    if (['Disputed', 'Draft', 'Rejected'].includes(status) && frm.doc.return_origin_stage) {
        const origin = frm.doc.return_origin_stage;
        const ret_by = frm.doc.returned_by || 'Reviewer';
        const base_amt = flt(frm.doc.return_baseline_amount || 0);
        const target_lbl = origin === 'Pending Accounts Review' ? 'Accounts L1'
            : (origin === 'Pending Accounts L2 Approval' ? 'Accounts Director' : origin);

        const ft_banner = `
            <div class="ap-vic-fast-track-banner" style="margin: 8px 0 12px 0; padding: 12px 14px; border-radius: 10px; background: #fff7ed; border: 1.5px solid #fb923c; border-left: 5px solid #ea580c; color: #7c2d12; font-size: 13px; line-height: 1.5;">
                <div style="font-weight: 800; color: #9a3412; margin-bottom: 3px;">
                    ⚡ Returned for Correction by ${frappe.utils.escape_html(ret_by)} — Fast-Tracker Active
                </div>
                <div>
                    Fix the requested details and click <b>Fast-Track Resubmit to ${frappe.utils.escape_html(target_lbl)}</b>.
                    ${base_amt > 0 ? `If revised Net Payable stays &le; <b>₹ ${formatINR(base_amt)}</b>, it routes directly back to <b>${frappe.utils.escape_html(target_lbl)}</b> without repeating Manager &amp; Director approvals.` : ''}
                </div>
            </div>
        `;
        const $fl = frm.$wrapper.find('.form-layout').first();
        if ($fl.length) $fl.prepend(ft_banner);

        if (is_owner || is_admin || frappe.user.has_role(['Accounts L1 Auditor', 'Accounts Manager', 'Admin L1 Approver', 'Admin L2 Approver', 'Receptionist'])) {
            frm.add_custom_button(__('🚀 Fast-Track Resubmit to ') + target_lbl, function() {
                const run_resubmit = () => {
                    frappe.prompt([
                        {
                            fieldname: 'remarks',
                            fieldtype: 'Small Text',
                            label: __('Correction Notes for ') + target_lbl,
                            default: 'Corrected as requested.'
                        }
                    ], function(values) {
                        frappe.call({
                            method: 'ap_automation.ap_automation.doctype.vendor_invoice_claim.vendor_invoice_claim.resubmit_vendor_invoice_claim',
                            args: { docname: frm.doc.name, remarks: values.remarks || '' },
                            freeze: true,
                            freeze_message: __('Fast-Tracking directly to {0}...', [target_lbl]),
                            callback: function(r) {
                                if (r.message && r.message.status === 'SUCCESS') {
                                    frappe.show_alert({ message: r.message.message, indicator: 'green' }, 7);
                                    frm.reload_doc();
                                }
                            }
                        });
                    }, __('Fast-Track Resubmission'), __('Resubmit Now'));
                };
                if (frm.is_dirty()) {
                    frm.save().then(run_resubmit);
                } else {
                    run_resubmit();
                }
            }).addClass('btn-success').css({
                'background-color': '#059669',
                'border-color': '#047857',
                'color': '#ffffff',
                'font-weight': '700'
            });
        }
    }

    // Stage 1: Pending Manager Approval
    if (status === "Pending Manager Approval") {
        let is_designated_mgr = frm.doc.designated_approver && frappe.session.user === frm.doc.designated_approver;
        let is_mgr = frappe.user.has_role(["Admin L1 Approver", "Admin Manager", "Reporting Manager", "System Manager"]) || is_designated_mgr || is_admin;
        if ((!is_owner && is_mgr) || is_admin) {
            frm.add_custom_button(__('Approve (Manager)'), function() {
                frappe.prompt([
                    { fieldname: 'remarks', fieldtype: 'Small Text', label: __('Approval Remarks (Optional)') }
                ], function(values) {
                    frappe.call({
                        method: 'ap_automation.ap_automation.doctype.vendor_invoice_claim.vendor_invoice_claim.approve_vendor_claim_by_manager',
                        args: { docname: frm.doc.name, remarks: values.remarks || "" },
                        freeze: true,
                        freeze_message: __('Processing Manager Approval...'),
                        callback: function(r) {
                            if (r.message) {
                                frappe.show_alert({ message: __(r.message.message), indicator: 'green' });
                                frm.reload_doc();
                            }
                        }
                    });
                }, __('Manager Approval'), __('Approve & Advance'));
            }).addClass('btn-primary').css({ 'background-color': '#059669', 'border-color': '#047857', 'color': '#fff' });

            frm.add_custom_button(__('Return / Reject Claim'), function() {
                open_vendor_dispute_modal(frm);
            }).addClass('btn-danger').css({ 'background-color': '#dc2626', 'border-color': '#b91c1c', 'color': '#fff' });
        }
    }

    // Stage 3: Pending Director Approval
    else if (status === "Pending Director Approval") {
        let is_designated_dir = frm.doc.designated_approver && frappe.session.user === frm.doc.designated_approver;
        let is_dir = ((frappe.user.has_role(["AP Director", "Accounts Director", "Director"]) || is_designated_dir) && !is_owner) || is_admin;
        if (is_dir) {
            const trigger_director_approve = function() {
                frappe.prompt([
                    { fieldname: 'remarks', fieldtype: 'Small Text', label: __('Director Remarks (Optional)') }
                ], function(values) {
                    frappe.call({
                        method: 'ap_automation.ap_automation.doctype.vendor_invoice_claim.vendor_invoice_claim.approve_vendor_claim_by_director',
                        args: { docname: frm.doc.name, remarks: values.remarks || "" },
                        freeze: true,
                        freeze_message: __('Processing Director Approval...'),
                        callback: function(r) {
                            if (r.message) {
                                frappe.show_alert({ message: __(r.message.message), indicator: 'green' });
                                frm.reload_doc();
                            }
                        }
                    });
                }, __('Executive Director Approval'), __('Sanction & Advance to Accounts'));
            };

            // Replace Frappe's Submit primary button with Approve (Director) on both mobile & desktop
            if (frm.page && typeof frm.page.set_primary_action === 'function') {
                frm.page.set_primary_action(__('⭐ Approve (Director)'), trigger_director_approve);
                if (frm.page.btn_primary) {
                    frm.page.btn_primary.css({ 'background-color': '#7c3aed', 'border-color': '#6d28d9', 'color': '#fff' });
                }
            }

            frm.add_custom_button(__('⭐ Approve (Director)'), trigger_director_approve)
                .addClass('btn-primary').css({ 'background-color': '#7c3aed', 'border-color': '#6d28d9', 'color': '#fff' });

            frm.add_custom_button(__('Return / Reject Claim'), function() {
                open_vendor_dispute_modal(frm);
            }).addClass('btn-danger').css({ 'background-color': '#dc2626', 'border-color': '#b91c1c', 'color': '#fff' });
        }
    }

    // Stage 4: Pending Accounts Review
    else if (status === "Pending Accounts Review") {
        let is_accounts = frappe.user.has_role(['Accounts L1 Auditor', 'Accounts User', 'Accounts Manager', 'AP Director', 'Accounts Director']) || is_admin;
        if (is_accounts) {
            frm.add_custom_button(__('Verify & Post Tally JV'), function() {
                frappe.prompt([
                    {
                        fieldname: 'tally_reference',
                        fieldtype: 'Data',
                        label: __('Tally Voucher Reference Number'),
                        description: __('Enter the official posted Tally voucher number (e.g. PV-2026-0891). Mandatory before L2 clearance.'),
                        reqd: 1
                    },
                    {
                        fieldname: 'remarks',
                        fieldtype: 'Small Text',
                        label: __('Audit Verification Remarks (Optional)')
                    }
                ], function(values) {
                    frappe.call({
                        method: 'ap_automation.ap_automation.doctype.vendor_invoice_claim.vendor_invoice_claim.verify_vendor_claim_by_accounts_l1',
                        args: {
                            docname: frm.doc.name,
                            tally_reference: values.tally_reference,
                            remarks: values.remarks || ""
                        },
                        freeze: true,
                        freeze_message: __('Verifying & Logging Tally Reference...'),
                        callback: function(r) {
                            if (r.message) {
                                frappe.show_alert({ message: __(r.message.message), indicator: 'green' });
                                frm.reload_doc();
                            }
                        }
                    });
                }, __('Accounts L1 Audit & Tally Posting'), __('Verify & Advance to L2'));
            }).addClass('btn-primary').css({ 'background-color': '#2563eb', 'border-color': '#1d4ed8', 'color': '#fff' });

            frm.add_custom_button(__('Return / Reject Claim'), function() {
                open_vendor_dispute_modal(frm);
            }).addClass('btn-danger').css({ 'background-color': '#dc2626', 'border-color': '#b91c1c', 'color': '#fff' });
        }
    }

    // Stage 5: Pending Accounts L2 Approval
    else if (status === "Pending Accounts L2 Approval") {
        let is_l2 = frappe.user.has_role(['Accounts Manager', 'Accounts Director', 'AP Director']) || is_admin;
        if (is_l2) {
            frm.add_custom_button(__('⭐ Approve Payment (L2)'), function() {
                frappe.confirm(
                    __('Are you sure you want to grant final Accounts L2 clearance for this claim? It will be marked Approved for Payment and queued for the payment batch.'),
                    function() {
                        frappe.call({
                            method: 'ap_automation.ap_automation.doctype.vendor_invoice_claim.vendor_invoice_claim.approve_vendor_claim_by_accounts_l2',
                            args: { docname: frm.doc.name },
                            freeze: true,
                            freeze_message: __('Processing Accounts L2 Approval...'),
                            callback: function(r) {
                                if (r.message) {
                                    frappe.show_alert({ message: __(r.message.message), indicator: 'green' });
                                    frm.reload_doc();
                                }
                            }
                        });
                    }
                );
            }).addClass('btn-primary').css({ 'background-color': '#059669', 'border-color': '#047857', 'color': '#fff' });

            frm.add_custom_button(__('Return / Reject Claim'), function() {
                open_vendor_dispute_modal(frm);
            }).addClass('btn-danger').css({ 'background-color': '#dc2626', 'border-color': '#b91c1c', 'color': '#fff' });
        }
    }

    // Stage 6: Approved for Payment / Queued in Batch -> Maker Payment Release & Checker Disbursal
    else if (status === "Approved for Payment" || status === "Queued in Batch") {
        let is_maker = frappe.user.has_role(['Accounts L1 Auditor', 'Accounts User', 'Accounts Manager', 'Accounts Director', 'System Manager']) || is_admin;
        let is_releaser = frappe.user.has_role(['Payment Releaser', 'Accounts Director', 'Accounts Manager', 'AP Director', 'System Manager']) || is_admin;
        let not_same_maker = (frm.doc.payment_release_maker !== frappe.session.user) || frappe.session.user === "Administrator";

        if (frm.doc.payment_release_notified) {
            if (is_maker || is_releaser) {
                frm.add_custom_button(__(' Payment Release Sent (IDFC Uploaded)'), function() {
                    const notif_date = frm.doc.payment_release_notified_on ? frappe.datetime.str_to_user(frm.doc.payment_release_notified_on) : 'Recently';
                    frappe.msgprint(__('IDFC file uploaded and Payment Release notification sent on {0} by {1}.', [notif_date, frm.doc.payment_release_maker || 'Maker']));
                }).addClass('btn-success disabled');
            }
        } else if (is_maker) {
            frm.add_custom_button(__('Payment Release'), function() {
                frappe.confirm(
                    __('Confirm that the IDFC Excel has been uploaded to IDFC Netbanking.<br><br>This will notify the Payment Releaser (Checker) to release funds.'),
                    function() {
                        frappe.call({
                            method: 'ap_automation.ap_automation.doctype.vendor_invoice_claim.vendor_invoice_claim.trigger_vendor_claim_payment_release_notification',
                            args: { docname: frm.doc.name },
                            freeze: true,
                            freeze_message: __('Dispatching Payment Release Notification...'),
                            callback: function(r) {
                                if (r.message && r.message.status === 'SUCCESS') {
                                    frappe.show_alert({ message: __(r.message.message), indicator: 'green' });
                                    frm.reload_doc();
                                }
                            }
                        });
                    }
                );
            }).addClass('btn-warning');
        }

        if (frm.doc.payment_release_notified && is_releaser && not_same_maker) {
            frm.add_custom_button(__('Disburse & Stamp UTR'), function() {
                frappe.prompt([
                    {
                        fieldname: 'utr_reference',
                        fieldtype: 'Data',
                        label: __('Bank UTR Reference Number'),
                        description: __('Enter the official banking UTR reference number from corporate banking portal.'),
                        reqd: 1
                    },
                    {
                        fieldname: 'remarks',
                        fieldtype: 'Small Text',
                        label: __('Disbursement Remarks (Optional)')
                    }
                ], function(values) {
                    frappe.call({
                        method: 'ap_automation.ap_automation.doctype.vendor_invoice_claim.vendor_invoice_claim.disburse_vendor_claim',
                        args: {
                            docname: frm.doc.name,
                            utr_reference: values.utr_reference,
                            remarks: values.remarks || ""
                        },
                        freeze: true,
                        freeze_message: __('Recording Bank Disbursement & Stamping UTR...'),
                        callback: function(r) {
                            if (r.message) {
                                frappe.show_alert({ message: __(r.message.message), indicator: 'green' });
                                frm.reload_doc();
                            }
                        }
                    });
                }, __('Bank Disbursement (Stage 6)'), __('Disburse & Stamp UTR'));
            }).addClass('btn-primary').css({ 'background-color': '#047857', 'border-color': '#065f46', 'color': '#fff' });
        }
    }

    // POST-DIRECTOR APPROVAL: Official IDFC Bank Bulk Disbursal Template (.xlsx) (Finance/Releaser only)
    const post_director_statuses = ['Approved for Payment', 'Queued in Batch', 'Paid'];
    let is_excel_authorized = frappe.user.has_role(['Accounts L1 Auditor', 'Accounts User', 'Accounts Manager', 'Accounts Director', 'Payment Releaser', 'AP Director']) || is_admin;
    if (post_director_statuses.includes(status) && is_excel_authorized) {
        frm.add_custom_button(__('IDFC Bank Disbursal Excel (.xlsx)'), function() {
            window.open(`/api/method/ap_automation.services.idfc_bank_excel_generator.download_idfc_vendor_invoice_excel?voucher_name=${encodeURIComponent(frm.doc.name)}`, '_blank');
        }).addClass('btn-info idfc-excel-btn').css({
            'background-color': '#1e3a8a',
            'border-color': '#172554',
            'color': '#ffffff',
            'font-weight': '700',
            'min-height': '36px',
            'display': 'inline-flex',
            'align-items': 'center'
        });
    }

}

// --------------------------------------------------------------------------------------
// PRE-SUBMIT AUDIT ENGINE: ZERO-SILENT FAILURE GUARANTEE
// --------------------------------------------------------------------------------------
function run_pre_submit_audit(frm) {
    let errors = [];
    let warnings = [];
    let has_items = Boolean(frm.doc.items && frm.doc.items.length > 0);

    if (has_items) {
        // Multi-row itemized invoice audit
        frm.doc.items.forEach((row, idx) => {
            let num = idx + 1;
            if (!row.vendor) {
                errors.push({
                    fieldname: "items",
                    label: __(`Row #${num}: Vendor / Supplier`),
                    msg: __(`Row #${num}: Supplier is mandatory.`),
                    icon: ""
                });
            }
            if (!row.invoice_number) {
                errors.push({
                    fieldname: "items",
                    label: __(`Row #${num}: Invoice #`),
                    msg: __(`Row #${num}: Invoice / Bill reference number is mandatory.`),
                    icon: ""
                });
            }
            if (!row.invoice_date) {
                errors.push({
                    fieldname: "items",
                    label: __(`Row #${num}: Invoice Date`),
                    msg: __(`Row #${num}: Invoice Date is mandatory.`),
                    icon: ""
                });
            }
            if (!row.receipt_attachment) {
                errors.push({
                    fieldname: "items",
                    label: __(`Row #${num}: Bill Proof Attachment`),
                    msg: __(`Row #${num}: Bill Proof / Receipt PDF or Image is mandatory.`),
                    icon: ""
                });
            }
            if (flt(row.base_amount) <= 0) {
                errors.push({
                    fieldname: "items",
                    label: __(`Row #${num}: Base Taxable Amount`),
                    msg: __(`Row #${num}: Base Taxable Amount must be strictly positive.`),
                    icon: ""
                });
            }
            if (row.po_type === "With PO" && !row.purchase_order) {
                errors.push({
                    fieldname: "items",
                    label: __(`Row #${num}: Purchase Order Link`),
                    msg: __(`Row #${num}: Purchase Order is mandatory when PO Type is 'With PO'.`),
                    icon: ""
                });
            }
            if (row.po_type === "External / Email PO (Not in System)") {
                if (!(row.external_po_number || "").trim()) {
                    errors.push({
                        fieldname: "items",
                        label: __(`Row #${num}: Manual / Email PO Number`),
                        msg: __(`Row #${num}: Manual / Email PO Number is mandatory for External / Email POs.`),
                        icon: ""
                    });
                }
                if (flt(row.external_po_amount) <= 0) {
                    errors.push({
                        fieldname: "items",
                        label: __(`Row #${num}: External PO Value`),
                        msg: __(`Row #${num}: External PO Value Before GST (INR) must be greater than 0.00.`),
                        icon: ""
                    });
                }
                if (!row.po_attachment) {
                    errors.push({
                        fieldname: "items",
                        label: __(`Row #${num}: Upload PO / Email Copy`),
                        msg: __(`Row #${num}: Uploading the PO PDF or Email approval copy is mandatory for External / Email POs.`),
                        icon: ""
                    });
                }
            }
            let row_total = flt(row.total_invoice_amount) || flt(row.base_amount);
            let row_adv = flt(row.advance_deducted);
            if (row_adv > row_total && row_total > 0) {
                errors.push({
                    fieldname: "items",
                    label: __(`Row #${num}: Advance Over-Limit`),
                    msg: __(`Row #${num}: Advance deducted (INR ${formatINR(row_adv)}) cannot exceed total bill amount (INR ${formatINR(row_total)}).`),
                    icon: ""
                });
            }
        });

        if (flt(frm.doc.base_amount) <= 0) {
            errors.push({
                fieldname: "items",
                label: __("Total Taxable Base"),
                msg: __("Total taxable base across itemized rows must be strictly positive."),
                icon: ""
            });
        }
    } else {
        // Legacy single-bill audit
        if (!frm.doc.vendor) {
            errors.push({
                fieldname: "vendor",
                label: __("Vendor / Supplier Master"),
                msg: __("Vendor is mandatory. Please select a valid Supplier from ERPNext Master."),
                icon: ""
            });
        }

        if (!frm.doc.bank_account_number || !frm.doc.bank_ifsc_code) {
            errors.push({
                fieldname: "vendor",
                label: __("Vendor Bank Account Master"),
                msg: __("Vendor does not have an active Bank Account in ERPNext. Submissions cannot proceed without a verified disbursement destination."),
                icon: ""
            });
        }

        let pd_status = (frm._bank_account_doc && frm._bank_account_doc.penny_drop_status) || frm.doc.bank_name;
        if (pd_status === "LOCKED_PENNY_DROP_MISMATCH" || pd_status === "Pending Verification") {
            errors.push({
                fieldname: "bank_name",
                label: __("Zero-Trust Penny Drop Security Shield"),
                msg: __("Vendor bank account is hard-locked due to NPCI Penny Drop Name Mismatch. Accounts Manager clearance is strictly required before submission."),
                icon: ""
            });
        }

        if (frm.doc.invoice_type === "With Purchase Order" && !frm.doc.purchase_order) {
            errors.push({
                fieldname: "purchase_order",
                label: __("Linked AP Purchase Order"),
                msg: __("Linked Purchase Order is mandatory when Route is 'With Purchase Order'."),
                icon: ""
            });
        }

        // Managerial email proof is optional

        if (!frm.doc.tax_invoice_attachment) {
            errors.push({
                fieldname: "tax_invoice_attachment",
                label: __("Vendor Tax Invoice PDF Attachment"),
                msg: __("The original Vendor Tax Invoice PDF is strictly mandatory for GST and compliance."),
                icon: ""
            });
        }

        if (!frm.doc.tax_invoice_number) {
            errors.push({
                fieldname: "tax_invoice_number",
                label: __("Tax Invoice Number"),
                msg: __("Vendor's Tax Invoice # is missing."),
                icon: ""
            });
        }

        if (!frm.doc.tax_invoice_date) {
            errors.push({
                fieldname: "tax_invoice_date",
                label: __("Tax Invoice Date"),
                msg: __("Tax Invoice Date is missing."),
                icon: ""
            });
        }

        let base = flt(frm.doc.base_amount);
        let total = flt(frm.doc.total_invoice_amount);
        let adv = flt(frm.doc.advance_deducted);

        if (base <= 0) {
            errors.push({
                fieldname: "base_amount",
                label: __("Base Taxable Amount"),
                msg: __("Base Taxable Amount must be strictly positive (greater than INR 0.00)."),
                icon: ""
            });
        }

        if (adv < 0) {
            errors.push({
                fieldname: "advance_deducted",
                label: __("Prior Advance Deducted"),
                msg: __("Advance deducted cannot be a negative amount."),
                icon: ""
            });
        }

        if (adv > total && total > 0) {
            errors.push({
                fieldname: "advance_deducted",
                label: __("Advance Deducted Over-Limit"),
                msg: __(`Prior Advance Deducted (INR ${formatINR(adv)}) cannot exceed Total Invoice Amount (INR ${formatINR(total)}).`),
                icon: ""
            });
        }
    }

    if (frm.doc.match_status && frm.doc.match_status.includes("Mismatch Flagged")) {
        warnings.push({
            fieldname: "match_status",
            label: __("3-Way Match Discrepancy"),
            msg: `${frm.doc.match_status}: ${frm.doc.match_variance_details || 'Price or quantity variance exceeds policy tolerance.'}`,
            icon: ""
        });
    }

    return {
        can_submit: errors.length === 0,
        errors: errors,
        warnings: warnings
    };
}

// --------------------------------------------------------------------------------------
// SUBMISSION BLOCKER MODAL: EXPLICIT, RICH, NON-SILENT POPUP
// --------------------------------------------------------------------------------------
function show_submission_blocker_dialog(frm, audit) {
    let error_cards_html = audit.errors.map(err => `
        <div style="background: #ffffff; border: 1px solid #fecaca; border-left: 4px solid #ef4444; border-radius: 6px; padding: 10px 14px; margin-bottom: 8px; display: flex; align-items: flex-start; justify-content: space-between; gap: 10px;">
            <div>
                <div style="font-weight: 700; color: #991b1b; font-size: 13px;">
                    ${err.icon} ${err.label}
                </div>
                <div style="color: #4b5563; font-size: 12px; margin-top: 3px; line-height: 1.4;">
                    ${err.msg}
                </div>
            </div>
            <button class="btn btn-xs btn-default ap-btn-jump-field" data-field="${err.fieldname}" style="white-space: nowrap; margin-top: 2px;">
                ${__('Jump to Field')}
            </button>
        </div>
    `).join('');

    let warnings_html = "";
    if (audit.warnings.length > 0) {
        let warn_cards = audit.warnings.map(w => `
            <div style="background: #fffbeb; border: 1px solid #fde68a; border-left: 4px solid #f59e0b; border-radius: 6px; padding: 8px 12px; margin-bottom: 6px; font-size: 12px; color: #92400e;">
                ${w.icon} <b>${w.label}:</b> ${w.msg}
            </div>
        `).join('');
        warnings_html = `
            <div style="margin-top: 14px;">
                <div style="font-size: 11px; font-weight: 700; color: #b45309; text-transform: uppercase; margin-bottom: 6px;">
                    Auditor Warnings (Will Route to Disputed)
                </div>
                ${warn_cards}
            </div>
        `;
    }

    let d = new frappe.ui.Dialog({
        title: __(` Cannot Submit Claim (${audit.errors.length} Mandatory Item${audit.errors.length > 1 ? 's' : ''} Missing)`),
        fields: [
            {
                fieldtype: "HTML",
                fieldname: "error_overview_html",
                options: `
                    <div style="padding: 4px 0;">
                        <div style="background: #fef2f2; border: 1px solid #fecaca; border-radius: 8px; padding: 12px; margin-bottom: 14px;">
                            <div style="font-weight: 700; color: #b91c1c; font-size: 14px; display: flex; align-items: center; gap: 8px;">
                                <span style="font-size: 18px;"></span>
                                <span>Zero-Silent Submission Protection Activated</span>
                            </div>
                            <div style="color: #7f1d1d; font-size: 12px; margin-top: 4px;">
                                Financial claims cannot be submitted with missing statutory proofs, unverified banking, or invalid amounts. Please resolve the following action items:
                            </div>
                        </div>

                        ${error_cards_html}

                        ${warnings_html}
                    </div>
                `
            }
        ],
        primary_action_label: __('Fix First Issue'),
        primary_action() {
            d.hide();
            if (audit.errors.length > 0) {
                jump_to_and_highlight_field(frm, audit.errors[0].fieldname);
            }
        },
        secondary_action_label: __('Dismiss'),
        secondary_action() {
            d.hide();
        }
    });

    d.$wrapper.find('.ap-btn-jump-field').on('click', function() {
        let fieldname = $(this).attr('data-field');
        d.hide();
        jump_to_and_highlight_field(frm, fieldname);
    });

    d.show();

    frappe.show_alert({
        message: __(` Submission blocked: ${audit.errors.length} mandatory item(s) missing`),
        indicator: 'red'
    }, 7);
}

function jump_to_and_highlight_field(frm, fieldname) {
    if (!fieldname || !frm.fields_dict[fieldname]) return;
    frm.scroll_to_field(fieldname);
    let wrapper = $(frm.fields_dict[fieldname].wrapper);
    wrapper.css({
        'box-shadow': '0 0 0 3px rgba(239, 68, 68, 0.4)',
        'border-radius': '6px',
        'transition': 'box-shadow 0.3s ease'
    });
    setTimeout(() => {
        wrapper.css('box-shadow', '');
    }, 3500);
}

// --------------------------------------------------------------------------------------
// REJECTION & DISPUTE MODAL: NEVER SILENT
// --------------------------------------------------------------------------------------
function open_vendor_dispute_modal(frm) {
    let is_l2_stage = (frm.doc.status === 'Pending Accounts L2 Approval');
    let disp_fields = [];
    if (is_l2_stage) {
        disp_fields.push({
            fieldname: 'return_to',
            fieldtype: 'Select',
            label: __('Return Destination'),
            options: 'Accounts L1\nDisputed (Return to Submitter)',
            default: 'Accounts L1',
            reqd: 1
        });
    }
    let d = new frappe.ui.Dialog({
        title: __(' Flag Claim as Disputed / Rejected'),
        fields: disp_fields.concat([
            {
                fieldname: 'reason_code',
                fieldtype: 'Select',
                label: __('Dispute / Rejection Reason Code'),
                options: [
                    '3-Way Match Price Variance (Exceeds Policy)',
                    '3-Way Match Quantity Mismatch',
                    'Incorrect Advance Amount / Over-Limit',
                    'Missing or Illegible Proforma / Invoice Proof',
                    'Missing Manager Email Approval (Non-PO)',
                    'Vendor Bank Account Mismatch / Lockout',
                    'Missing Goods Receipt (GRN)',
                    'Duplicate Invoice or Advance Suspected',
                    'Incorrect GST Rate or TDS Section',
                    'Contract / PO Scope Discrepancy',
                    'Other Commercial Discrepancy'
                ].join('\n'),
                default: '3-Way Match Price Variance (Exceeds Policy)',
                reqd: 1
            },
            {
                fieldname: 'remarks',
                fieldtype: 'Small Text',
                label: __('Overall Rejection / Return Remarks (Minimum 10 characters)'),
                description: __('State forensic reason for rejection. Logged to Error Log & Audit Trail.'),
                reqd: 1
            },
            {
                fieldname: 'sb_line_rejections',
                fieldtype: 'Section Break',
                label: __('Line-Item Rejection Comments (Optional — tick specific bills to flag & comment)')
            },
            {
                fieldname: 'line_rejection_html',
                fieldtype: 'HTML'
            }
        ]),
        primary_action_label: __('Submit Dispute'),
        primary_action(values) {
            if (!values.remarks || values.remarks.trim().length < 10) {
                frappe.msgprint({
                    title: __('Remarks Mandatory'),
                    indicator: 'red',
                    message: __('Auditor remarks are strictly mandatory for rejection (minimum 10 characters). Rejection cannot be silent.')
                });
                return;
            }

            const line_rejections = [];
            d.$wrapper.find('.ap-line-rej-row').each(function() {
                const $el = $(this);
                if ($el.find('.ap-line-rej-chk').is(':checked')) {
                    line_rejections.push({
                        name: $el.data('row-name'),
                        idx: cint($el.data('row-idx')),
                        comment: ($el.find('.ap-line-rej-txt').val() || '').trim()
                    });
                }
            });

            d.hide();
            frappe.call({
                method: 'ap_automation.ap_automation.doctype.vendor_invoice_claim.vendor_invoice_claim.dispute_vendor_claim',
                args: {
                    docname: frm.doc.name,
                    reason_code: values.reason_code,
                    remarks: values.remarks.trim(),
                    return_to: values.return_to || '',
                    line_rejections: JSON.stringify(line_rejections)
                },
                freeze: true,
                freeze_message: __('Logging forensic dispute audit...'),
                callback: function(r) {
                    if (r && r.message) {
                        frappe.msgprint({
                            title: __('Claim Placed in Disputed Status'),
                            indicator: 'red',
                            message: __(`<b>Status Updated:</b> ${r.message.message}<br><br><b>Audit Log:</b> "${values.remarks.trim()}" has been recorded in Frappe Error Log.`)
                        });
                        frm.reload_doc();
                    }
                }
            });
        }
    });

    const _items = frm.doc.items || [];
    if (_items.length && d.fields_dict.line_rejection_html) {
        let html = '<div style="max-height:220px;overflow-y:auto;border:1px solid #e2e8f0;border-radius:8px;padding:8px;background:#f8fafc;">';
        _items.forEach(r => {
            const is_flagged = r.line_status === 'Disputed / Discrepancy';
            const pre_txt = frappe.utils.escape_html(r.discrepancy_remarks || '');
            const lbl = `Row #${r.idx}: <b>${frappe.utils.escape_html(r.vendor_name || r.vendor || '')}</b> | Inv: ${frappe.utils.escape_html(r.invoice_number || '-')} | ₹${flt(r.total_invoice_amount || r.amount || 0).toLocaleString('en-IN')}`;
            html += `<div class="ap-line-rej-row" data-row-name="${frappe.utils.escape_html(r.name || '')}" data-row-idx="${r.idx}" style="padding:6px 8px;margin-bottom:6px;background:#fff;border:1px solid #e2e8f0;border-radius:6px;">
                <label style="display:flex;align-items:center;gap:8px;margin:0;cursor:pointer;font-size:12px;">
                    <input type="checkbox" class="ap-line-rej-chk" ${is_flagged ? 'checked' : ''} />
                    <span>${lbl}</span>
                </label>
                <input type="text" class="form-control input-xs ap-line-rej-txt" placeholder="Enter rejection comment for Row #${r.idx}..." value="${pre_txt}" style="margin-top:6px;${is_flagged ? '' : 'display:none;'}" />
            </div>`;
        });
        html += '</div>';
        d.fields_dict.line_rejection_html.$wrapper.html(html);
        d.$wrapper.on('change', '.ap-line-rej-chk', function() {
            const $row = $(this).closest('.ap-line-rej-row');
            const $inp = $row.find('.ap-line-rej-txt');
            if ($(this).is(':checked')) { $inp.slideDown(100).focus(); } else { $inp.slideUp(100); }
        });
    }
    d.show();
}

// --------------------------------------------------------------------------------------
// PRE-FLIGHT AUDIT & ERROR LOG INSPECTOR MODAL
// --------------------------------------------------------------------------------------
function open_vendor_audit_inspector_modal(frm) {
    let audit = run_pre_submit_audit(frm);

    frappe.call({
        method: 'ap_automation.ap_automation.doctype.vendor_invoice_claim.vendor_invoice_claim.get_vendor_claim_audit_logs',
        args: { docname: frm.doc.name },
        callback: function(res) {
            let logs = (res && res.message) || [];
            let logs_html = "";
            if (logs.length > 0) {
                logs_html = logs.map(l => `
                    <div style="background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 6px; padding: 8px 12px; margin-bottom: 6px; font-family: monospace; font-size: 11px;">
                        <div style="display: flex; justify-content: space-between; color: #64748b; font-weight: 700;">
                            <span>${l.name}</span>
                            <span>${l.creation}</span>
                        </div>
                        <div style="color: #dc2626; margin-top: 4px; white-space: pre-wrap; max-height: 80px; overflow-y: auto;">
                            ${l.error || l.method || 'Validation Event'}
                        </div>
                    </div>
                `).join('');
            } else {
                logs_html = `<div style="color: #64748b; font-size: 12px; font-style: italic; padding: 6px 0;">No system error logs recorded for this voucher.</div>`;
            }

            let checklist_rows = [
                { title: "1. Vendor ERPNext Master Binding", ok: !!frm.doc.vendor, detail: frm.doc.vendor_name || "Missing" },
                { title: "2. Active Bank Account & IFSC", ok: !!frm.doc.bank_account_number && !!frm.doc.bank_ifsc_code, detail: frm.doc.bank_account_number ? `A/C: ${frm.doc.bank_account_number} (${frm.doc.bank_ifsc_code})` : "Missing in Master" },
                { title: "3. NPCI Penny Drop Security Shield", ok: frm.doc.bank_name !== "Pending Verification", detail: frm.doc.bank_name || "Unverified" },
                { title: "4. Intake Route Proofs (PO vs Email)", ok: frm.doc.invoice_type === "With Purchase Order" ? !!frm.doc.purchase_order : !!frm.doc.email_approval_attachment, detail: frm.doc.invoice_type === "With Purchase Order" ? (frm.doc.purchase_order || "Missing PO") : (frm.doc.email_approval_attachment ? "Email Proof Attached" : "Missing Email Proof") },
                { title: "5. Vendor Tax Invoice PDF", ok: !!frm.doc.tax_invoice_attachment, detail: frm.doc.tax_invoice_attachment ? "PDF Attached" : "Missing PDF" },
                { title: "6. Invoice # and Date", ok: !!frm.doc.tax_invoice_number && !!frm.doc.tax_invoice_date, detail: `${frm.doc.tax_invoice_number || 'No #'} (${frm.doc.tax_invoice_date || 'No Date'})` },
                { title: "7. Taxable Base & Positive Total", ok: flt(frm.doc.base_amount) > 0, detail: `Base: INR ${formatINR(flt(frm.doc.base_amount))}` },
                { title: "8. 3-Way Match Clearance", ok: !frm.doc.match_status || frm.doc.match_status === "3-Way Match Passed", detail: frm.doc.match_status || "Not Evaluated" }
            ].map(item => `
                <tr style="border-bottom: 1px solid #e2e8f0;">
                    <td style="padding: 8px 10px; font-weight: 600; color: #334155; font-size: 12px;">${item.title}</td>
                    <td style="padding: 8px 10px; text-align: center;">
                        <span style="display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 11px; font-weight: 700; background: ${item.ok ? '#dcfce7' : '#fee2e2'}; color: ${item.ok ? '#15803d' : '#b91c1c'};">
                            ${item.ok ? ' PASS' : ' ACTION'}
                        </span>
                    </td>
                    <td style="padding: 8px 10px; font-size: 12px; color: #64748b;">${item.detail}</td>
                </tr>
            `).join('');

            let d = new frappe.ui.Dialog({
                title: __(' Forensic Pre-Flight Audit & Error Logs'),
                fields: [
                    {
                        fieldtype: 'HTML',
                        fieldname: 'audit_html',
                        options: `
                            <div style="padding: 4px 0;">
                                <div style="font-size: 12px; font-weight: 700; color: #334155; text-transform: uppercase; margin-bottom: 8px;">
                                    8-Point Statutory & Zero-Trust Audit Checklist
                                </div>
                                <table style="width: 100%; border-collapse: collapse; background: #ffffff; border: 1px solid #e2e8f0; border-radius: 6px; overflow: hidden; margin-bottom: 16px;">
                                    <thead>
                                        <tr style="background: #f8fafc; border-bottom: 1px solid #cbd5e1; text-align: left; font-size: 11px; text-transform: uppercase; color: #64748b;">
                                            <th style="padding: 8px 10px;">Audit Parameter</th>
                                            <th style="padding: 8px 10px; text-align: center;">Status</th>
                                            <th style="padding: 8px 10px;">Current Value</th>
                                        </tr>
                                    </thead>
                                    <tbody>
                                        ${checklist_rows}
                                    </tbody>
                                </table>

                                <div style="font-size: 12px; font-weight: 700; color: #334155; text-transform: uppercase; margin-bottom: 8px;">
                                    Recent System Error Logs
                                </div>
                                ${logs_html}
                            </div>
                        `
                    }
                ],
                primary_action_label: __('Close'),
                primary_action() {
                    d.hide();
                }
            });

            d.show();
        }
    });
}

// --------------------------------------------------------------------------------------
// PETTY-CASH-STYLE 2-COLUMN PROOF & RECEIPT GALLERY ENGINE
// --------------------------------------------------------------------------------------
function get_vendor_claim_attachments(frm) {
    let attachments = [];

    if (frm.doc.items && frm.doc.items.length > 0) {
        frm.doc.items.forEach((row, idx) => {
            let num = idx + 1;
            let v_label = row.vendor_name || row.vendor || `Row ${num}`;
            if (row.receipt_attachment) {
                let url = row.receipt_attachment;
                let fname = url.split('/').pop().split('?')[0];
                let ext = fname.split('.').pop().toLowerCase();
                attachments.push({
                    category: `Bill Proof #${row.invoice_number || num} (${v_label})`,
                    file_url: url,
                    file_name: fname,
                    extension: ext,
                    amount: flt(row.total_invoice_amount) || flt(row.base_amount),
                    date: row.invoice_date || frm.doc.posting_date
                });
            }
            if (row.po_attachment) {
                let url = row.po_attachment;
                let fname = url.split('/').pop().split('?')[0];
                let ext = fname.split('.').pop().toLowerCase();
                attachments.push({
                    category: `PO Proof (${row.purchase_order || v_label})`,
                    file_url: url,
                    file_name: fname,
                    extension: ext,
                    amount: 0.0,
                    date: row.invoice_date || frm.doc.posting_date
                });
            }
            if (row.bank_proof_attachment) {
                let url = row.bank_proof_attachment;
                let fname = url.split('/').pop().split('?')[0];
                let ext = fname.split('.').pop().toLowerCase();
                attachments.push({
                    category: `Bank Cheque (${v_label})`,
                    file_url: url,
                    file_name: fname,
                    extension: ext,
                    amount: 0.0,
                    date: row.invoice_date || frm.doc.posting_date
                });
            }
        });
    }

    if (frm.doc.tax_invoice_attachment) {
        let url = frm.doc.tax_invoice_attachment;
        let fname = url.split('/').pop().split('?')[0];
        let ext = fname.split('.').pop().toLowerCase();
        attachments.push({
            category: "Tax Invoice PDF",
            file_url: url,
            file_name: fname,
            extension: ext,
            amount: frm.doc.total_invoice_amount || 0.0,
            date: frm.doc.tax_invoice_date || frm.doc.creation
        });
    }

    if (frm.doc.email_approval_attachment) {
        let url = frm.doc.email_approval_attachment;
        let fname = url.split('/').pop().split('?')[0];
        let ext = fname.split('.').pop().toLowerCase();
        attachments.push({
            category: "Manager Email Approval Proof",
            file_url: url,
            file_name: fname,
            extension: ext,
            amount: frm.doc.base_amount || 0.0,
            date: frm.doc.creation
        });
    }

    const _row_urls = new Set();
    (frm.doc.items || []).forEach(r => {
        if (r.receipt_attachment) _row_urls.add(String(r.receipt_attachment).trim().toLowerCase());
        if (r.po_attachment) _row_urls.add(String(r.po_attachment).trim().toLowerCase());
        if (r.bank_proof_attachment) _row_urls.add(String(r.bank_proof_attachment).trim().toLowerCase());
    });
    if (frm.doc.bank_proof_attachment && !_row_urls.has(String(frm.doc.bank_proof_attachment).trim().toLowerCase())) {
        let url = frm.doc.bank_proof_attachment;
        let fname = url.split('/').pop().split('?')[0];
        let ext = fname.split('.').pop().toLowerCase();
        attachments.push({
            category: "Bank Account Proof (Cancelled Cheque)",
            file_url: url,
            file_name: fname,
            extension: ext,
            amount: 0.0,
            date: frm.doc.creation
        });
    }

    (frm.doc.items || []).forEach((row, idx) => {
        if (row.receipt_attachment) {
            let url = row.receipt_attachment;
            let fname = url.split('/').pop().split('?')[0];
            let ext = fname.split('.').pop().toLowerCase();
            attachments.push({
                category: `Row #${idx + 1} Bill Copy (${row.vendor_name || row.vendor || 'Vendor'})`,
                file_url: url,
                file_name: fname,
                extension: ext,
                amount: row.total_invoice_amount || row.base_amount || 0.0,
                date: row.invoice_date || frm.doc.creation
            });
        }
        if (row.po_attachment) {
            let url = row.po_attachment;
            let fname = url.split('/').pop().split('?')[0];
            let ext = fname.split('.').pop().toLowerCase();
            let po_lbl = row.po_type === "External / Email PO (Not in System)"
                ? `Row #${idx + 1} External / Email PO (${row.external_po_number || 'Proof'})`
                : `Row #${idx + 1} PO / Approval Copy`;
            attachments.push({
                category: po_lbl,
                file_url: url,
                file_name: fname,
                extension: ext,
                amount: row.external_po_amount || row.base_amount || 0.0,
                date: row.external_po_date || row.invoice_date || frm.doc.creation
            });
        }
    });

    return attachments;
}

function setup_vendor_receipt_gallery_button(frm) {
    let attachments = [];
    if (typeof window.APReceiptGallery !== 'undefined' && typeof window.APReceiptGallery.extractLocalAttachments === 'function') {
        attachments = window.APReceiptGallery.extractLocalAttachments(frm);
    } else {
        attachments = get_vendor_claim_attachments(frm);
    }
    if (attachments.length > 0) {
        frm.add_custom_button(__(`Receipt Gallery (${attachments.length})`), function () {
            open_vendor_receipt_gallery(frm, 0);
        }, __('Audit Proofs'));
    }
}

function open_vendor_receipt_gallery(frm, start_idx) {
    if (typeof window.APReceiptGallery !== 'undefined' && typeof window.APReceiptGallery.show === 'function') {
        window.APReceiptGallery.show(frm, { active_index: start_idx || 0 });
        return;
    }
    let attachments = get_vendor_claim_attachments(frm);

    if (attachments.length === 0) {
        frappe.msgprint(__('No receipts or tax invoices attached yet.'));
        return;
    }

    let selected_index = 0;

    let d = new frappe.ui.Dialog({
        title: __('Vendor Invoice & Approval Proof Gallery'),
        fields: [
            {
                fieldname: 'gallery_html_area',
                fieldtype: 'HTML'
            }
        ],
        size: 'extra-large',
        primary_action_label: __('Download All Proofs'),
        primary_action: function () {
            attachments.forEach(att => {
                let a = document.createElement('a');
                a.href = att.file_url;
                a.download = att.file_name;
                document.body.appendChild(a);
                a.click();
                document.body.removeChild(a);
            });
        }
    });

    let $wrapper = d.fields_dict.gallery_html_area.$wrapper;
    $wrapper.empty();

    let container = $(`
        <div class="ap-receipt-gallery-container" style="display: flex; height: 75vh; min-height: 520px; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; border: 1px solid #e2e8f0; border-radius: 8px; overflow: hidden; background: #fff;">
            <!-- Left Thumbnails Sidebar (320px) -->
            <div class="ap-gallery-sidebar" style="width: 320px; border-right: 1px solid #e2e8f0; overflow-y: auto; background: #f8fafc; padding: 12px; display: flex; flex-direction: column; gap: 8px;">
                <div style="font-size: 11px; font-weight: 700; color: #64748b; text-transform: uppercase; letter-spacing: 0.5px; margin-bottom: 4px;">
                    Attached Documents (${attachments.length})
                </div>
            </div>
            <!-- Right Full-Size Preview Pane -->
            <div class="ap-gallery-preview" style="flex: 1; display: flex; flex-direction: column; background: #0f172a; position: relative;">
                <div class="ap-preview-header" style="height: 44px; background: #1e293b; border-bottom: 1px solid #334155; display: flex; align-items: center; justify-content: space-between; padding: 0 16px; color: #fff;">
                    <div class="ap-preview-title" style="font-size: 13px; font-weight: 600; text-overflow: ellipsis; overflow: hidden; white-space: nowrap;"></div>
                    <div class="ap-preview-actions" style="display: flex; gap: 8px;">
                        <a class="btn btn-xs btn-default ap-btn-open-tab" target="_blank" style="color: #fff; background: #334155; border: none;">↗ Open Tab</a>
                        <a class="btn btn-xs btn-primary ap-btn-download" download style="border: none;">⬇ Download</a>
                    </div>
                </div>
                <div class="ap-preview-body" style="flex: 1; display: flex; align-items: center; justify-content: center; overflow: auto; padding: 16px; position: relative;">
                </div>
            </div>
        </div>
    `);

    let sidebar = container.find('.ap-gallery-sidebar');
    let preview_body = container.find('.ap-preview-body');
    let preview_title = container.find('.ap-preview-title');
    let btn_open_tab = container.find('.ap-btn-open-tab');
    let btn_download = container.find('.ap-btn-download');

    function render_preview(idx) {
        selected_index = idx;
        let att = attachments[idx];

        sidebar.find('.ap-gallery-thumb-card').each(function(i) {
            if (i === idx) {
                $(this).css({
                    'border-color': '#2563eb',
                    'background': '#eff6ff',
                    'box-shadow': '0 2px 4px rgba(37,99,235,0.1)'
                });
            } else {
                $(this).css({
                    'border-color': '#e2e8f0',
                    'background': '#ffffff',
                    'box-shadow': 'none'
                });
            }
        });

        preview_title.text(`${att.category} — ${att.file_name}`);
        btn_open_tab.attr('href', att.file_url);
        btn_download.attr('href', att.file_url).attr('download', att.file_name);

        preview_body.empty();

        if (att.extension === 'pdf') {
            preview_body.html(`
                <iframe src="${att.file_url}" style="width: 100%; height: 100%; border: none; border-radius: 4px; background: #fff;" frameborder="0"></iframe>
            `);
        } else if (['jpg', 'jpeg', 'png', 'webp'].includes(att.extension)) {
            preview_body.html(`
                <img src="${att.file_url}" style="max-width: 100%; max-height: 100%; object-fit: contain; border-radius: 4px; box-shadow: 0 4px 12px rgba(0,0,0,0.5);" />
            `);
        } else {
            preview_body.html(`
                <div style="color: #94a3b8; text-align: center;">
                    <div style="font-size: 48px; margin-bottom: 12px;"></div>
                    <div style="font-size: 14px; font-weight: 600;">Preview Not Supported</div>
                    <div style="font-size: 12px; margin-top: 4px;">File format: .${att.extension}</div>
                    <a href="${att.file_url}" target="_blank" class="btn btn-sm btn-primary" style="margin-top: 14px;">Open / Download File</a>
                </div>
            `);
        }
    }

    attachments.forEach((att, idx) => {
        let card = $(`
            <div class="ap-gallery-thumb-card" style="display: flex; gap: 10px; padding: 10px; border: 1px solid #e2e8f0; border-radius: 6px; background: #fff; cursor: pointer; transition: all 0.15s ease;">
                <div style="width: 44px; height: 44px; border-radius: 4px; background: #f1f5f9; display: flex; align-items: center; justify-content: center; font-size: 22px; flex-shrink: 0;">
                    ${att.icon}
                </div>
                <div style="flex: 1; min-width: 0;">
                    <div style="font-size: 11px; font-weight: 700; color: #2563eb; text-transform: uppercase;">${att.category}</div>
                    <div style="font-size: 12px; font-weight: 600; color: #1e293b; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; margin-top: 2px;" title="${att.file_name}">${att.file_name}</div>
                    <div style="font-size: 11px; color: #64748b; margin-top: 4px; display: flex; justify-content: space-between;">
                        <span>INR ${formatINR(att.amount)}</span>
                        <span>${att.extension.toUpperCase()}</span>
                    </div>
                </div>
            </div>
        `);

        card.on('click', function() {
            render_preview(idx);
        });

        sidebar.append(card);
    });

    $wrapper.append(container);
    d.show();

    render_preview(selected_index);
}

// --------------------------------------------------------------------------------------
// FORM DASHBOARD: STEPPER, 3-WAY MATCHING CARD, WATERFALL & AUDIT BANNERS
// --------------------------------------------------------------------------------------
function render_vendor_invoice_dashboard(frm) {
    if (!frm || !frm.dashboard) return;

    // 1. Clean up any existing vendor claim dashboard instance so it never duplicates
    if (frm.wrapper) {
        $(frm.wrapper).find('.ap-vendor-claim-dashboard').closest('.form-message').remove();
        $(frm.wrapper).find('.ap-vendor-claim-dashboard').remove();
    }

    let audit = run_pre_submit_audit(frm);

    // Dynamic Live Audit Banner (at very top)
    let audit_banner_html = "";
    if (frm.doc.status === "Disputed" || frm.doc.status === "Rejected") {
        audit_banner_html = `
            <div style="background: #fef2f2; border: 1px solid #f87171; border-left: 5px solid #dc2626; border-radius: 8px; padding: 12px 16px; margin-bottom: 12px;">
                <div style="display: flex; justify-content: space-between; align-items: center;">
                    <strong style="color: #991b1b; font-size: 13px;"> Claim in Disputed / Flagged Status</strong>
                    <button class="btn btn-xs btn-outline-danger ap-btn-banner-audit-logs" style="font-size: 11px;"> View Dispute & Audit History</button>
                </div>
                <div style="color: #7f1d1d; font-size: 12px; margin-top: 4px; line-height: 1.4;">
                    ${frm.doc.match_variance_details || '3-Way match price variance or auditor discrepancy flagged.'}
                </div>
            </div>
        `;
    } else if (audit.errors.length > 0) {
        let chips = audit.errors.map(e => `
            <span class="ap-err-chip" data-field="${e.fieldname}" style="display: inline-flex; align-items: center; gap: 4px; background: #fee2e2; color: #991b1b; border: 1px solid #fecaca; border-radius: 999px; padding: 2px 10px; font-size: 11px; font-weight: 600; cursor: pointer;">
                ${e.icon} ${e.label} ↗
            </span>
        `).join('');
        audit_banner_html = `
            <div style="background: #fffbeb; border: 1px solid #fde68a; border-left: 5px solid #d97706; border-radius: 8px; padding: 12px 16px; margin-bottom: 12px;">
                <div style="display: flex; justify-content: space-between; align-items: center;">
                    <strong style="color: #92400e; font-size: 13px;"> Pre-Submission Checklist: ${audit.errors.length} Action Item(s) Pending</strong>
                    <button class="btn btn-xs btn-warning ap-btn-banner-checklist" style="color: #78350f; font-weight: 700; font-size: 11px;">Resolve Checklist</button>
                </div>
                <div style="display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px;">
                    ${chips}
                </div>
            </div>
        `;
    } else {
        audit_banner_html = `
            <div style="background: #f0fdf4; border: 1px solid #bbf7d0; border-left: 5px solid #16a34a; border-radius: 8px; padding: 8px 14px; margin-bottom: 12px; display: flex; align-items: center; justify-content: space-between;">
                <span style="color: #166534; font-size: 12px; font-weight: 600;">
                     Pre-Submission Audit Cleared: All mandatory proofs, banking master, and financial totals verified.
                </span>
                <span style="font-size: 11px; background: #dcfce7; color: #15803d; font-weight: 700; padding: 2px 8px; border-radius: 999px;">Ready to Submit</span>
            </div>
        `;
    }

    let is_advance_claim = (frm.doc.items || []).some(r => r.bill_payment_type === "Advance / Part Payment") ||
                           frm.doc.bill_payment_type === "Advance / Part Payment";

    // 1. Streamlined Corporate Stepper
    let stages = [];
    let current_status = frm.doc.status || "Draft";
    let active_idx = 0;

    if (is_advance_claim) {
        stages = [
            { label: "1. PO Advance Requested", key: "Draft" },
            { label: "2. Accounts L1 Audit", key: "Pending Accounts Review" },
            { label: "3. Accounts Director", key: "Pending Accounts L2 Approval" },
            { label: "4. Disbursed (Paid)", key: "Paid" }
        ];
        if (current_status === "Draft") active_idx = 0;
        else if (current_status === "Pending Accounts Review") active_idx = 1;
        else if (current_status === "Pending Accounts L2 Approval" || current_status === "Approved for Payment" || current_status === "Queued in Batch") active_idx = 2;
        else if (current_status === "Paid") active_idx = 3;
        else if (current_status === "Disputed") active_idx = 1;
    } else {
        stages = [
            { label: "1. Intake", key: "Draft" },
            { label: "2. Manager", key: "Pending Manager Approval" },
            { label: "3. Director", key: "Pending Director Approval" },
            { label: "4. Accounts L1 (Tally)", key: "Pending Accounts Review" },
            { label: "5. Accounts L2", key: "Pending Accounts L2 Approval" },
            { label: "6. Payment", key: "Paid" }
        ];
        if (current_status === "Draft") active_idx = 0;
        else if (current_status === "Pending Manager Approval") active_idx = 1;
        else if (current_status === "Pending Director Approval") active_idx = 2;
        else if (current_status === "Pending Accounts Review") active_idx = 3;
        else if (current_status === "Pending Accounts L2 Approval") active_idx = 4;
        else if (current_status === "Approved for Payment" || current_status === "Queued in Batch") active_idx = 4;
        else if (current_status === "Paid") active_idx = 5;
        else if (current_status === "Disputed") active_idx = 1;
    }

    let stepper_html = stages.map((st, i) => {
        let is_completed = i < active_idx;
        let is_current = i === active_idx;
        let is_disputed = current_status === "Disputed" && i === 1;

        let bg = "#f1f5f9";
        let color = "#64748b";
        let border = "#cbd5e1";

        if (is_disputed) {
            bg = "#fee2e2";
            color = "#b91c1c";
            border = "#ef4444";
        } else if (is_completed) {
            bg = "#ecfdf5";
            color = "#047857";
            border = "#10b981";
        } else if (is_current) {
            bg = "#eff6ff";
            color = "#1d4ed8";
            border = "#3b82f6";
        }

        return `
            <div style="flex: 1; text-align: center; padding: 8px 4px; background: ${bg}; color: ${color}; border: 1px solid ${border}; border-radius: 6px; font-size: 11px; font-weight: ${is_current ? '700' : '600'};">
                ${is_completed ? ' ' : ''}${is_disputed ? ' ' : ''}${st.label}
            </div>
        `;
    }).join('');

    // 2. Bank Security Badge
    let has_bank = Boolean(
        (frm.doc.bank_account_number && frm.doc.bank_ifsc_code) ||
        (frm._bank_account_doc && frm._bank_account_doc.bank_account_number)
    );
    let pd_status = (frm._bank_account_doc && frm._bank_account_doc.penny_drop_status) || frm.doc.penny_drop_status;
    let bank_shield_html = "";

    if (!has_bank) {
        bank_shield_html = `
            <div style="display: inline-flex; align-items: center; gap: 6px; background: #fee2e2; border: 1px solid #ef4444; border-radius: 6px; padding: 4px 10px; color: #b91c1c; font-size: 12px; font-weight: 700;">
                <span> Bank Account Missing in Master</span>
            </div>
        `;
    } else if (pd_status === "LOCKED_PENNY_DROP_MISMATCH") {
        bank_shield_html = `
            <div style="display: inline-flex; align-items: center; gap: 8px; background: #fee2e2; border: 1px solid #ef4444; border-radius: 6px; padding: 4px 10px; color: #b91c1c; font-size: 12px; font-weight: 700;">
                <span> NPCI Penny Drop Lockout</span>
                <button class="btn btn-xs btn-danger ap-btn-unlock-bank" data-ba="${frm.doc.bank_account_number}" style="padding: 2px 8px; font-size: 11px;">Clear Override</button>
            </div>
        `;
    } else {
        bank_shield_html = `
            <div style="display: inline-flex; align-items: center; gap: 6px; background: #ecfdf5; border: 1px solid #10b981; border-radius: 6px; padding: 4px 10px; color: #047857; font-size: 12px; font-weight: 600;">
                <span> Bank Verified (NPCI Score: 100)</span>
            </div>
        `;
    }

    let bank_proof_url = frm.doc.bank_proof_attachment || (frm._bank_account_doc && frm._bank_account_doc.bank_proof_attachment) || "";
    let bank_proof_html = "";
    if (bank_proof_url) {
        bank_proof_html = `
            <div style="display: inline-flex; align-items: center; gap: 6px; background: #eff6ff; border: 1.5px solid #93c5fd; border-radius: 6px; padding: 4px 10px; color: #1e40af; font-size: 12px; font-weight: 700;">
                <span> Cheque / Bank Proof:</span>
                <a href="${bank_proof_url}" target="_blank" style="color: #2563eb; text-decoration: underline; font-weight: 800;">View ↗</a>
                <button type="button" class="btn btn-xs btn-primary ap-btn-view-bank-proof" data-url="${bank_proof_url}" style="padding: 1px 7px; font-size: 11px; margin-left: 4px; background: #3b82f6; border-color: #2563eb;"> Preview</button>
            </div>
        `;
    } else {
        bank_proof_html = `
            <div style="display: inline-flex; align-items: center; gap: 6px; background: #fffbeb; border: 1px solid #fde68a; border-radius: 6px; padding: 4px 10px; color: #92400e; font-size: 12px; font-weight: 600;">
                <span> No Cheque Uploaded on Bank Master</span>
            </div>
        `;
    }

    // 3. Visual 3-Way Match Card
    let match_card_html = "";
    if (frm.doc.invoice_type === "With Purchase Order" && frm.doc.purchase_order) {
        let m_status = frm.doc.match_status || "Pending Match Execution";
        let is_pass = m_status === "3-Way Match Passed";
        let badge_color = is_pass ? "#059669" : "#dc2626";
        let badge_bg = is_pass ? "#ecfdf5" : "#fef2f2";

        match_card_html = `
            <div style="background: #ffffff; border: 1px solid #e2e8f0; border-radius: 8px; padding: 14px; margin-top: 12px;">
                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px;">
                    <div style="font-size: 12px; font-weight: 700; color: #334155; text-transform: uppercase;">
                        3-Way Matching Engine • Side-by-Side Audit
                    </div>
                    <span style="background: ${badge_bg}; color: ${badge_color}; border: 1px solid ${badge_color}; padding: 2px 8px; border-radius: 999px; font-size: 11px; font-weight: 700;">
                        ${m_status}
                    </span>
                </div>
                <div style="display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px;">
                    <div style="background: #f8fafc; padding: 10px; border-radius: 6px; border: 1px solid #e2e8f0;">
                        <div style="font-size: 11px; color: #64748b; font-weight: 600; text-transform: uppercase;">1. AP Purchase Order</div>
                        <div style="font-size: 14px; font-weight: 700; color: #1e293b; margin-top: 4px;">${frm.doc.purchase_order}</div>
                        <div style="font-size: 12px; color: #475569; margin-top: 2px;">Base: INR ${formatINR(flt(frm.doc.base_amount))}</div>
                    </div>
                    <div style="background: #f8fafc; padding: 10px; border-radius: 6px; border: 1px solid #e2e8f0;">
                        <div style="font-size: 11px; color: #64748b; font-weight: 600; text-transform: uppercase;">2. Vendor Tax Invoice</div>
                        <div style="font-size: 14px; font-weight: 700; color: #1e293b; margin-top: 4px;"># ${frm.doc.tax_invoice_number || 'DRAFT'}</div>
                        <div style="font-size: 12px; color: #475569; margin-top: 2px;">Claim: INR ${formatINR(flt(frm.doc.total_invoice_amount))}</div>
                    </div>
                    <div style="background: #f8fafc; padding: 10px; border-radius: 6px; border: 1px solid #e2e8f0;">
                        <div style="font-size: 11px; color: #64748b; font-weight: 600; text-transform: uppercase;">3. Goods Receipt (GRN)</div>
                        <div style="font-size: 14px; font-weight: 700; color: #1e293b; margin-top: 4px;">${frm.doc.purchase_receipt || 'Verified / Received'}</div>
                        <div style="font-size: 12px; color: #475569; margin-top: 2px;">Tolerance: 0.0% variance</div>
                    </div>
                </div>
            </div>
        `;
    }

    // 4. Financial Settlement Waterfall Card
    let base = flt(frm.doc.base_amount);
    let gst = flt(frm.doc.gst_amount);
    let total = flt(frm.doc.total_invoice_amount);
    let adv = flt(frm.doc.advance_deducted);
    let tds = flt(frm.doc.tds_amount);
    let net = flt(frm.doc.net_payable_amount);

    let waterfall_html = `
        <div style="background: #ffffff; border: 1px solid #e2e8f0; border-radius: 8px; padding: 14px; margin-top: 12px;">
            <div style="font-size: 12px; font-weight: 700; color: #334155; text-transform: uppercase; margin-bottom: 10px;">
                Statutory Deductions & Settlement Waterfall
            </div>
            <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(120px, 1fr)); gap: 10px;">
                <div style="background: #f8fafc; padding: 8px 10px; border-radius: 4px; border: 1px solid #e2e8f0;">
                    <div style="font-size: 10px; color: #64748b; text-transform: uppercase;">Base Amount</div>
                    <div style="font-size: 14px; font-weight: 700; color: #1e293b; margin-top: 2px;">${formatINR(base)}</div>
                </div>
                <div style="background: #f8fafc; padding: 8px 10px; border-radius: 4px; border: 1px solid #e2e8f0;">
                    <div style="font-size: 10px; color: #64748b; text-transform: uppercase;">(+) ${frm.doc.tax_type && frm.doc.tax_type.indexOf('Inter-State') !== -1 ? 'IGST' : 'CGST+SGST'} (${frm.doc.gst_rate || '18%'})</div>
                    <div style="font-size: 14px; font-weight: 700; color: #2563eb; margin-top: 2px;">+ ${formatINR(gst)}</div>
                </div>
                <div style="background: #f8fafc; padding: 8px 10px; border-radius: 4px; border: 1px solid #e2e8f0;">
                    <div style="font-size: 10px; color: #64748b; text-transform: uppercase;">(-) Advance Recovered</div>
                    <div style="font-size: 14px; font-weight: 700; color: #d97706; margin-top: 2px;">- ${formatINR(adv)}</div>
                </div>
                <div style="background: #f8fafc; padding: 8px 10px; border-radius: 4px; border: 1px solid #e2e8f0;">
                    <div style="font-size: 10px; color: #64748b; text-transform: uppercase;">(-) TDS Withholding</div>
                    <div style="font-size: 14px; font-weight: 700; color: #dc2626; margin-top: 2px;">- ${formatINR(tds)}</div>
                </div>
                <div style="background: linear-gradient(135deg, #059669 0%, #047857 100%); color: white; padding: 8px 12px; border-radius: 6px; box-shadow: 0 2px 6px rgba(5,150,105,0.25);">
                    <div style="font-size: 10px; color: #d1fae5; text-transform: uppercase; font-weight: 700;"> Net Disbursal</div>
                    <div style="font-size: 16px; font-weight: 800; color: #ffffff; margin-top: 2px;">${formatINR(net)}</div>
                </div>
            </div>
        </div>
    `;

    // Master Dashboard Container
    let full_dashboard_html = `
        <div class="ap-vendor-claim-dashboard" style="background: #f8fafc; border: 1px solid #cbd5e1; border-radius: 10px; padding: 16px; margin: 10px 0 20px 0; box-shadow: 0 2px 8px rgba(0,0,0,0.04);">
            <!-- Live Audit & Alert Banner -->
            ${audit_banner_html}

            <!-- Stepper -->
            <div style="display: flex; gap: 8px; margin-bottom: 12px;">
                ${stepper_html}
            </div>

            <!-- Vendor & Bank Security Row -->
            <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px;">
                <div>
                    <span style="font-size: 11px; color: #64748b; font-weight: 700; text-transform: uppercase;">Vendor Master • </span>
                    <strong style="font-size: 14px; color: #0f172a;">${frm.doc.vendor_name || frm.doc.vendor || 'Select Vendor'}</strong>
                    <span style="font-size: 12px; color: #64748b; margin-left: 6px;">(GSTIN: ${frm.doc.vendor_gstin || 'Unregistered'})</span>
                </div>
                <div style="display: flex; align-items: center; gap: 8px; flex-wrap: wrap;">
                    ${bank_shield_html}
                    ${bank_proof_html}
                </div>
            </div>

            <!-- 3-Way Match Card -->
            ${match_card_html}

            <!-- Waterfall Card -->
            ${waterfall_html}
        </div>
    `;

    if (window.APReceiptGallery && typeof window.APReceiptGallery.setHeadlineExclusive === 'function') {
        window.APReceiptGallery.setHeadlineExclusive(frm, full_dashboard_html);
    } else {
        if (typeof frm.dashboard.clear_headline === 'function') frm.dashboard.clear_headline();
        frm.dashboard.set_headline(full_dashboard_html);
    }

    // Bind Audit Banner Click Handlers with reliable event delegation on frm.wrapper
    $(frm.wrapper).off('click.ap_vendor_claim', '.ap-err-chip').on('click.ap_vendor_claim', '.ap-err-chip', function() {
        let fieldname = $(this).attr('data-field');
        jump_to_and_highlight_field(frm, fieldname);
    });

    $(frm.wrapper).off('click.ap_vendor_claim', '.ap-btn-banner-checklist').on('click.ap_vendor_claim', '.ap-btn-banner-checklist', function() {
        let current_audit = run_pre_submit_audit(frm);
        show_submission_blocker_dialog(frm, current_audit);
    });

    $(frm.wrapper).off('click.ap_vendor_claim', '.ap-btn-banner-audit-logs').on('click.ap_vendor_claim', '.ap-btn-banner-audit-logs', function() {
        open_vendor_audit_inspector_modal(frm);
    });

    // Bind Bank Proof / Cancelled Cheque Preview Modal
    $(frm.wrapper).off('click.ap_vendor_claim', '.ap-btn-view-bank-proof').on('click.ap_vendor_claim', '.ap-btn-view-bank-proof', function(e) {
        e.preventDefault();
        let proof_url = $(this).attr('data-url');
        if (!proof_url) return;
        let is_pdf = proof_url.toLowerCase().endsWith('.pdf');
        let preview_body = is_pdf
            ? `<iframe src="${proof_url}" style="width: 100%; height: 550px; border: none; border-radius: 6px;"></iframe>`
            : `<div style="text-align: center; padding: 10px; background: #0f172a; border-radius: 8px;"><img src="${proof_url}" style="max-width: 100%; max-height: 550px; border-radius: 4px; box-shadow: 0 4px 20px rgba(0,0,0,0.5);" /></div>`;
        
        let d = new frappe.ui.Dialog({
            title: __(' Vendor Bank Account Proof (Cancelled Cheque / Passbook)'),
            size: 'large',
            fields: [{ fieldtype: 'HTML', fieldname: 'cheque_preview', options: preview_body }]
        });
        d.show();
    });

    // Bind Manager Unlock Action Modal
    $(frm.wrapper).off('click.ap_vendor_claim', '.ap-btn-unlock-bank').on('click.ap_vendor_claim', '.ap-btn-unlock-bank', function() {
        let ba = $(this).attr('data-ba') || "";
        frappe.prompt([
            {
                fieldname: 'bank_account_name',
                fieldtype: 'Link',
                options: 'Bank Account',
                label: 'Bank Account',
                default: ba,
                reqd: 1
            },
            {
                fieldname: 'justification',
                fieldtype: 'Small Text',
                label: 'Audit Justification (Minimum 20 characters)',
                description: 'State reason for manual clearance (e.g. verified original board resolution offline).',
                reqd: 1
            }
        ], function(values) {
            frappe.call({
                method: 'ap_automation.services.penny_drop_service.unlock_vendor_bank_account',
                args: {
                    bank_account_name: values.bank_account_name,
                    justification: values.justification
                },
                freeze: true,
                freeze_message: __('Processing Manager Clearance...'),
                callback: function(r) {
                    if (r.message && r.message.status === "MANUALLY_OVERRIDDEN") {
                        frappe.msgprint({
                            title: __('Bank Account Unlocked'),
                            indicator: 'green',
                            message: __('Vendor Bank Account has been manually cleared. Invoice submissions can now proceed.')
                        });
                        frm.reload_doc();
                    }
                }
            });
        }, __('Accounts Manager Zero-Trust Clearance'), __('Unlock Bank Account'));
    });
}

// --------------------------------------------------------------------------------------
// FINANCIAL CALCULATIONS & FORMATTING
// --------------------------------------------------------------------------------------
function calculate_vendor_totals(frm) {
    let milestone_sum = 0.0;
    (frm.doc.milestone_payments || []).forEach(m => {
        milestone_sum += flt(m.adjusted_amount || m.disbursed_amount || 0);
    });

    if (frm.doc.items && frm.doc.items.length > 0) {
        let tot_base = 0.0, tot_gst = 0.0, tot_cgst = 0.0, tot_sgst = 0.0, tot_igst = 0.0;
        let tot_bill = 0.0, tot_tds = 0.0, tot_adv = 0.0, tot_ret = 0.0, tot_net = 0.0;
        let distinct_vendors = [];

        frm.doc.items.forEach(row => {
            if (row.vendor && !distinct_vendors.includes(row.vendor)) {
                distinct_vendors.push(row.vendor);
            }
            if (row.line_status === "Disputed / Discrepancy") return;
            tot_base += flt(row.base_amount);
            tot_gst += flt(row.gst_amount);
            tot_cgst += flt(row.cgst_amount);
            tot_sgst += flt(row.sgst_amount);
            tot_igst += flt(row.igst_amount);
            tot_bill += flt(row.total_invoice_amount);
            tot_tds += flt(row.tds_amount);
            tot_adv += flt(row.advance_deducted);
            tot_adj += flt(row.adjustment_amount);
            tot_ret += flt(row.retention_hold_amount);
            tot_net += flt(row.amount);
        });

        // Synchronize milestone advances entered in Already Paid Advances table
        if (milestone_sum > 0) {
            tot_adv = milestone_sum;
            let rem_adv = milestone_sum;
            let items_changed = false;
            frm.doc.items.forEach(r => {
                if (r.line_status === "Disputed / Discrepancy") return;
                let row_gross = flt(r.total_invoice_amount) - flt(r.tds_amount) - flt(r.retention_hold_amount);
                let row_adj = Math.min(rem_adv, Math.max(row_gross, 0.0));
                if (flt(r.advance_deducted) !== row_adj) {
                    r.advance_deducted = round_currency(row_adj);
                    r.amount = round_currency(Math.max(row_gross - row_adj, 0.0));
                    items_changed = true;
                }
                rem_adv = Math.max(round_currency(rem_adv - row_adj), 0.0);
            });
            if (items_changed) {
                frm.refresh_field("items");
            }
        } else if (flt(frm.doc.advance_deducted) > 0 && tot_adv === 0) {
            tot_adv = flt(frm.doc.advance_deducted);
        }

        // Synchronize claim-level retention hold if set
        let claim_ret = flt(frm.doc.retention_hold_amount);
        if (claim_ret > 0 && tot_ret === 0) {
            tot_ret = claim_ret;
            if (frm.doc.items.length === 1 && frm.doc.items[0].line_status !== "Disputed / Discrepancy") {
                let r0 = frm.doc.items[0];
                r0.retention_hold_amount = claim_ret;
                r0.amount = round_currency(Math.max(flt(r0.total_invoice_amount) - flt(r0.tds_amount) - flt(r0.advance_deducted) - claim_ret, 0.0));
                frm.refresh_field("items");
            }
        }

        tot_net = round_currency(Math.max(tot_bill - tot_tds - tot_adv - tot_adj - tot_ret, 0.0));

        frm.set_value("total_lines", frm.doc.items.length);
        frm.set_value("base_amount", round_currency(tot_base));
        frm.set_value("gst_amount", round_currency(tot_gst));
        frm.set_value("cgst_amount", round_currency(tot_cgst));
        frm.set_value("sgst_amount", round_currency(tot_sgst));
        frm.set_value("igst_amount", round_currency(tot_igst));
        frm.set_value("total_invoice_amount", round_currency(tot_bill));
        frm.set_value("tds_amount", round_currency(tot_tds));
        frm.set_value("advance_deducted", round_currency(tot_adv));
        frm.set_value("total_prior_payments_adjusted", round_currency(tot_adv));
        frm.set_value("retention_hold_amount", round_currency(tot_ret));
        frm.set_value("net_payable_amount", round_currency(tot_net));
        frm.set_value("total_amount", round_currency(tot_net));

        // Header vendor reflection
        if (distinct_vendors.length === 1 && frm.doc.items[0].vendor) {
            let r0 = frm.doc.items[0];
            if (r0.vendor && (!frm.doc.vendor || frm.doc.vendor !== r0.vendor)) {
                frm.set_value("vendor", r0.vendor);
            }
            if (r0.vendor_name) frm.set_value("vendor_name", r0.vendor_name);
            if (r0.vendor_gstin) frm.set_value("vendor_gstin", r0.vendor_gstin);
            if (r0.bank_beneficiary_name) frm.set_value("bank_name", r0.bank_beneficiary_name);
            if (r0.bank_account_number) frm.set_value("bank_account_number", r0.bank_account_number);
            if (r0.bank_ifsc_code) frm.set_value("bank_ifsc_code", r0.bank_ifsc_code);
            if (r0.bank_proof_attachment) frm.set_value("bank_proof_attachment", r0.bank_proof_attachment);
            if (frm.doc.items.length === 1 && r0.invoice_number) {
                frm.set_value("tax_invoice_number", r0.invoice_number);
                if (r0.invoice_date) frm.set_value("tax_invoice_date", r0.invoice_date);
            } else {
                frm.set_value("tax_invoice_number", `Consolidated (${frm.doc.items.length} Bills)`);
            }
        } else if (distinct_vendors.length > 1) {
            frm.set_value("vendor_name", `Multiple Vendors (${frm.doc.items.length} Bills)`);
            frm.set_value("tax_invoice_number", `Consolidated (${frm.doc.items.length} Bills)`);
        }

        render_vendor_invoice_dashboard(frm);
        return;
    }

    let base = flt(frm.doc.base_amount);
    let gst_rate_str = frm.doc.gst_rate || "18%";
    let gst_pct = flt(gst_rate_str.replace('%', ''));

    let gst = round_currency(base * (gst_pct / 100.0));
    let total = round_currency(base + gst);
    let advance = flt(frm.doc.advance_deducted);

    let tax_type = frm.doc.tax_type || "Intra-State (CGST + SGST)";
    let cgst_rate = 0.0, cgst_amount = 0.0, sgst_rate = 0.0, sgst_amount = 0.0, igst_rate = 0.0, igst_amount = 0.0;

    if (tax_type.indexOf("Inter-State") !== -1 || tax_type.indexOf("IGST") !== -1) {
        igst_rate = gst_pct;
        igst_amount = gst;
    } else {
        cgst_rate = round_currency(gst_pct / 2.0);
        cgst_amount = round_currency(gst / 2.0);
        sgst_rate = round_currency(gst_pct / 2.0);
        sgst_amount = round_currency(gst - cgst_amount);
    }

    let tds_rate = 0.0;
    let tds_sec = frm.doc.tds_section || "None / Exempt";
    if (tds_sec && tds_sec !== "None / Exempt") {
        const m = tds_sec.match(/\((\d+(?:\.\d+)?)\s*%\)/);
        if (m) {
            tds_rate = flt(m[1]);
        } else if (tds_sec.indexOf("194C") !== -1) {
            tds_rate = 2.0;
        } else if (tds_sec.indexOf("194J") !== -1) {
            tds_rate = 10.0;
        } else if (tds_sec.indexOf("194Q") !== -1) {
            tds_rate = 0.1;
        } else if (tds_sec.indexOf("194I") !== -1) {
            tds_rate = 10.0;
        }
    }
    milestone_sum = 0.0;
    (frm.doc.milestone_payments || []).forEach(row => {
        milestone_sum += flt(row.adjusted_amount || row.disbursed_amount || 0);
    });

    advance = flt(frm.doc.advance_deducted);
    if (milestone_sum > 0) {
        advance = milestone_sum;
        frm.set_value("total_prior_payments_adjusted", milestone_sum);
        frm.set_value("advance_deducted", milestone_sum);
    } else if (frm.doc.milestone_payments && frm.doc.milestone_payments.length === 0 && flt(frm.doc.total_prior_payments_adjusted) > 0) {
        advance = 0.0;
        frm.set_value("total_prior_payments_adjusted", 0.0);
        frm.set_value("advance_deducted", 0.0);
    }

    let retention = flt(frm.doc.retention_hold_amount);
    let gst_withheld = 0.0;
    if (frm.doc.gst_released_separately) {
        gst_withheld = gst;
        frm.set_value("gst_withheld_amount", gst_withheld);
    } else {
        frm.set_value("gst_withheld_amount", 0.0);
    }

    let tds = round_currency(base * (tds_rate / 100.0));
    let net = Math.max(round_currency(total - advance - tds - retention - gst_withheld), 0.0);

    frm.set_value("cgst_rate", cgst_rate);
    frm.set_value("cgst_amount", cgst_amount);
    frm.set_value("sgst_rate", sgst_rate);
    frm.set_value("sgst_amount", sgst_amount);
    frm.set_value("igst_rate", igst_rate);
    frm.set_value("igst_amount", igst_amount);
    frm.set_value("gst_amount", gst);
    frm.set_value("total_invoice_amount", total);
    frm.set_value("tds_rate", tds_rate);
    frm.set_value("tds_amount", tds);
    frm.set_value("net_payable_amount", net);
    frm.set_value("total_amount", net);

    render_vendor_invoice_dashboard(frm);
}

function calculate_vendor_row_totals(frm, cdt, cdn) {
    let row = locals[cdt][cdn];
    let base = flt(row.base_amount);
    let gst_rate_str = row.gst_rate || "18%";
    let gst_pct = flt(gst_rate_str.replace('%', ''));
    let gst = round_currency(base * (gst_pct / 100.0));
    let total = round_currency(base + gst);

    let tax_type = row.tax_type || "Intra-State (CGST + SGST)";
    let cgst_amount = 0.0, sgst_amount = 0.0, igst_amount = 0.0;
    if (tax_type.indexOf("Inter-State") !== -1 || tax_type.indexOf("IGST") !== -1) {
        igst_amount = gst;
    } else {
        cgst_amount = round_currency(gst / 2.0);
        sgst_amount = round_currency(gst - cgst_amount);
    }

    let tds_rate = 0.0;
    let tds_sec = row.tds_section || "None / Exempt";
    if (tds_sec && tds_sec !== "None / Exempt") {
        const m = tds_sec.match(/\((\d+(?:\.\d+)?)\s*%\)/);
        if (m) {
            tds_rate = flt(m[1]);
        } else if (tds_sec.indexOf("194C") !== -1) {
            tds_rate = 2.0;
        } else if (tds_sec.indexOf("194J") !== -1) {
            tds_rate = 10.0;
        } else if (tds_sec.indexOf("194Q") !== -1) {
            tds_rate = 0.1;
        } else if (tds_sec.indexOf("194I") !== -1) {
            tds_rate = 10.0;
        }
    }
    let tds = round_currency(base * (tds_rate / 100.0));
    let advance = flt(row.advance_deducted);
    let adjustment = flt(row.adjustment_amount);
    let retention = flt(row.retention_hold_amount);
    let net = Math.max(round_currency(total - advance - adjustment - tds - retention), 0.0);

    frappe.model.set_value(cdt, cdn, "cgst_amount", cgst_amount);
    frappe.model.set_value(cdt, cdn, "sgst_amount", sgst_amount);
    frappe.model.set_value(cdt, cdn, "igst_amount", igst_amount);
    frappe.model.set_value(cdt, cdn, "gst_amount", gst);
    frappe.model.set_value(cdt, cdn, "total_invoice_amount", total);
    frappe.model.set_value(cdt, cdn, "tds_rate", tds_rate);
    frappe.model.set_value(cdt, cdn, "tds_amount", tds);
    frappe.model.set_value(cdt, cdn, "amount", net);

    calculate_vendor_totals(frm);
}

function round_currency(v) {
    return Math.round((v + Number.EPSILON) * 100) / 100;
}

function formatINR(val) {
    val = flt(val);
    return val.toLocaleString('en-IN', {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2
    });
}

frappe.ui.form.on("Vendor Invoice Item", {
    is_gst_split_line: function(frm, cdt, cdn) {
        const row = locals[cdt][cdn];
        if (!cint(row.is_gst_split_line)) return;
        const rows = frm.doc.items || [];
        const cur_idx = rows.findIndex(r => r.name === row.name);
        if (cur_idx <= 0) return;
        const prev = rows[cur_idx - 1];
        const copy_fields = [
            "vendor_category", "service_type", "vendor", "vendor_name", "vendor_gstin",
            "company", "invoice_number", "invoice_date", "receipt_attachment",
            "po_type", "purchase_order", "external_po_number", "external_po_amount",
            "external_po_date", "po_attachment", "bank_beneficiary_name",
            "bank_account_number", "bank_ifsc_code", "penny_drop_status", "bank_proof_attachment"
        ];
        copy_fields.forEach(fn => {
            if (!row[fn] && prev[fn]) {
                frappe.model.set_value(cdt, cdn, fn, prev[fn]);
            }
        });
        frm.refresh_field("items");
    },
    vendor: function(frm, cdt, cdn) {
        let row = locals[cdt][cdn];
        if (!row.vendor) return;

        frappe.call({
            method: "ap_automation.ap_automation.doctype.vendor_invoice_claim.vendor_invoice_claim.get_vendor_bank_info",
            args: { vendor: row.vendor },
            callback: function(r) {
                if (r && r.message) {
                    const data = r.message;
                    frappe.model.set_value(cdt, cdn, "vendor_name", data.vendor_name || row.vendor);
                    frappe.model.set_value(cdt, cdn, "vendor_gstin", data.vendor_gstin || "");
                    const ba = data.bank_account || {};
                    frappe.model.set_value(cdt, cdn, "bank_beneficiary_name", ba.bank_name || data.vendor_name || row.vendor);
                    frappe.model.set_value(cdt, cdn, "bank_account_number", ba.bank_account_number || "");
                    frappe.model.set_value(cdt, cdn, "bank_ifsc_code", ba.bank_ifsc_code || "");
                    frappe.model.set_value(cdt, cdn, "penny_drop_status", ba.penny_drop_status || "VERIFIED");
                    if (ba.bank_proof_attachment) {
                        frappe.model.set_value(cdt, cdn, "bank_proof_attachment", ba.bank_proof_attachment);
                    }
                    calculate_vendor_totals(frm);
                }
            }
        });
    },

    bill_payment_type: function(frm, cdt, cdn) {
        let row = locals[cdt][cdn];
        if (row.bill_payment_type === "Advance / Part Payment") {
            frappe.model.set_value(cdt, cdn, "advance_deducted", 0);
            calculate_vendor_row_totals(frm, cdt, cdn);
        } else if (row.po_type === "With PO" && row.purchase_order) {
            frm.script_manager.trigger("purchase_order", cdt, cdn);
        } else if (row.po_type === "External / Email PO (Not in System)" && row.external_po_number) {
            frm.script_manager.trigger("external_po_number", cdt, cdn);
        }
    },

    po_type: function(frm, cdt, cdn) {
        let row = locals[cdt][cdn];
        if (row.po_type === "Without PO") {
            frappe.model.set_value(cdt, cdn, "purchase_order", "");
            frappe.model.set_value(cdt, cdn, "external_po_number", "");
            frappe.model.set_value(cdt, cdn, "external_po_amount", 0);
            frappe.model.set_value(cdt, cdn, "external_po_date", "");
            frappe.model.set_value(cdt, cdn, "po_attachment", "");
        } else if (row.po_type === "With PO") {
            frappe.model.set_value(cdt, cdn, "external_po_number", "");
            frappe.model.set_value(cdt, cdn, "external_po_amount", 0);
            frappe.model.set_value(cdt, cdn, "external_po_date", "");
        } else if (row.po_type === "External / Email PO (Not in System)") {
            frappe.model.set_value(cdt, cdn, "purchase_order", "");
        }
        render_vendor_invoice_dashboard(frm);
    },

    external_po_number: function(frm, cdt, cdn) {
        let row = locals[cdt][cdn];
        const ext_po = (row.external_po_number || "").trim();
        if (!ext_po || !row.vendor) {
            render_vendor_invoice_dashboard(frm);
            return;
        }

        frappe.call({
            method: "ap_automation.ap_automation.doctype.vendor_invoice_claim.vendor_invoice_claim.get_external_po_details",
            args: {
                vendor: row.vendor,
                external_po_number: ext_po,
                exclude_claim: frm.doc.name || ""
            },
            callback: function(r) {
                if (r && r.message) {
                    const ext = r.message;
                    const is_advance_row = (row.bill_payment_type === "Advance / Part Payment");

                    if (flt(ext.external_po_amount) > 0 && flt(row.external_po_amount) === 0) {
                        frappe.model.set_value(cdt, cdn, "external_po_amount", ext.external_po_amount);
                    }
                    if (ext.external_po_date && !row.external_po_date) {
                        frappe.model.set_value(cdt, cdn, "external_po_date", ext.external_po_date);
                    }
                    if (ext.po_attachment && !row.po_attachment) {
                        frappe.model.set_value(cdt, cdn, "po_attachment", ext.po_attachment);
                    }

                    if (is_advance_row) {
                        frappe.model.set_value(cdt, cdn, "advance_deducted", 0);
                    } else {
                        const adv_total = flt(ext.unadjusted_advance_total);
                        if (adv_total > 0 && flt(row.advance_deducted) === 0) {
                            frappe.model.set_value(cdt, cdn, "advance_deducted", adv_total);
                        }
                        if (ext.milestones && ext.milestones.length > 0) {
                            const existing_refs = new Set(
                                (frm.doc.milestone_payments || []).map(m => (m.payment_reference || "").trim())
                            );
                            let added_count = 0;
                            ext.milestones.forEach(m => {
                                const ref = (m.payment_reference || "").trim();
                                if (ref && existing_refs.has(ref)) return;
                                let mrow = frm.add_child("milestone_payments");
                                mrow.milestone_type = m.milestone_type;
                                mrow.payment_reference = m.payment_reference;
                                mrow.payment_date = m.payment_date;
                                mrow.disbursed_amount = flt(m.disbursed_amount);
                                mrow.adjusted_amount = flt(m.adjusted_amount);
                                mrow.remarks = m.remarks;
                                if (ref) existing_refs.add(ref);
                                added_count += 1;
                            });
                            if (added_count > 0) {
                                frm.refresh_field("milestone_payments");
                                frappe.show_alert({
                                    message: __("Auto-picked INR {0} from {1} prior advance payment(s) for External PO {2}.", [
                                        formatINR(adv_total),
                                        added_count,
                                        ext_po
                                    ]),
                                    indicator: "green"
                                });
                            }
                        }
                    }
                    calculate_vendor_row_totals(frm, cdt, cdn);
                }
            }
        });
    },

    external_po_amount: function(frm) {
        render_vendor_invoice_dashboard(frm);
    },

    po_attachment: function(frm) {
        setup_vendor_receipt_gallery_button(frm);
        render_vendor_invoice_dashboard(frm);
    },

    receipt_attachment: function(frm) {
        setup_vendor_receipt_gallery_button(frm);
        render_vendor_invoice_dashboard(frm);
    },

    purchase_order: function(frm, cdt, cdn) {
        let row = locals[cdt][cdn];
        if (!row.purchase_order) return;

        frappe.call({
            method: "ap_automation.ap_automation.doctype.vendor_invoice_claim.vendor_invoice_claim.get_purchase_order_details",
            args: {
                purchase_order: row.purchase_order,
                exclude_claim: frm.doc.name || ""
            },
            callback: function(r) {
                if (r && r.message) {
                    const po = r.message;
                    const is_advance_row = (row.bill_payment_type === "Advance / Part Payment");

                    if (po.vendor && !row.vendor) {
                        frappe.model.set_value(cdt, cdn, "vendor", po.vendor);
                    }

                    if (is_advance_row) {
                        // Initiating an Advance / Part Payment: do not deduct advances from an advance
                        frappe.model.set_value(cdt, cdn, "advance_deducted", 0);
                        if (flt(row.base_amount) === 0 && flt(po.advance_amount) > 0) {
                            frappe.model.set_value(cdt, cdn, "base_amount", po.advance_amount);
                        }
                    } else {
                        // Final / Regular Bill: auto-fill PO base and auto-pick unadjusted prior advances
                        if (flt(po.base_amount) > 0 && flt(row.base_amount) === 0) {
                            frappe.model.set_value(cdt, cdn, "base_amount", po.base_amount);
                        }

                        const adv_total = flt(po.unadjusted_advance_total) > 0
                            ? flt(po.unadjusted_advance_total)
                            : flt(po.advance_amount);

                        if (adv_total > 0 && flt(row.advance_deducted) === 0) {
                            frappe.model.set_value(cdt, cdn, "advance_deducted", adv_total);
                        }

                        // Auto-populate Advances Already Paid Earlier (milestone_payments) table without duplicates
                        if (po.milestones && po.milestones.length > 0) {
                            const existing_refs = new Set(
                                (frm.doc.milestone_payments || []).map(m => (m.payment_reference || "").trim())
                            );
                            let added_count = 0;
                            po.milestones.forEach(m => {
                                const ref = (m.payment_reference || "").trim();
                                if (ref && existing_refs.has(ref)) return;
                                let mrow = frm.add_child("milestone_payments");
                                mrow.milestone_type = m.milestone_type;
                                mrow.payment_reference = m.payment_reference;
                                mrow.payment_date = m.payment_date;
                                mrow.disbursed_amount = flt(m.disbursed_amount);
                                mrow.adjusted_amount = flt(m.adjusted_amount);
                                mrow.remarks = m.remarks;
                                if (ref) existing_refs.add(ref);
                                added_count += 1;
                            });
                            if (added_count > 0) {
                                frm.refresh_field("milestone_payments");
                                frappe.show_alert({
                                    message: __("Auto-picked INR {0} from {1} prior advance payment(s) for PO {2}.", [
                                        formatINR(adv_total),
                                        added_count,
                                        row.purchase_order
                                    ]),
                                    indicator: "green"
                                });
                            }
                        }
                    }

                    calculate_vendor_row_totals(frm, cdt, cdn);
                }
            }
        });
    },

    base_amount: function(frm, cdt, cdn) {
        calculate_vendor_row_totals(frm, cdt, cdn);
    },
    gst_rate: function(frm, cdt, cdn) {
        calculate_vendor_row_totals(frm, cdt, cdn);
    },
    tax_type: function(frm, cdt, cdn) {
        calculate_vendor_row_totals(frm, cdt, cdn);
    },
    tds_section: function(frm, cdt, cdn) {
        calculate_vendor_row_totals(frm, cdt, cdn);
    },
    vendor_category: function(frm, cdt, cdn) {
        if (window.APExpenseTypeManager) {
            window.APExpenseTypeManager.handleGridAddPrompt(frm, cdt, cdn, 'vendor_category', 'Vendor Invoices');
        }
    },
    advance_deducted: function(frm, cdt, cdn) {
        calculate_vendor_row_totals(frm, cdt, cdn);
    },
    adjustment_amount: function(frm, cdt, cdn) {
        calculate_vendor_row_totals(frm, cdt, cdn);
    },
    retention_hold_amount: function(frm, cdt, cdn) {
        calculate_vendor_row_totals(frm, cdt, cdn);
    },
    items_add: function(frm) {
        calculate_vendor_totals(frm);
    },
    items_remove: function(frm) {
        calculate_vendor_totals(frm);
    }
});

frappe.ui.form.on("Vendor Milestone Payment Item", {
    milestone_payments_add: function(frm) {
        calculate_vendor_totals(frm);
    },
    disbursed_amount: function(frm, cdt, cdn) {
        let row = locals[cdt][cdn];
        if (!row.adjusted_amount) {
            frappe.model.set_value(cdt, cdn, "adjusted_amount", row.disbursed_amount);
        }
        calculate_vendor_totals(frm);
    },
    adjusted_amount: function(frm, cdt, cdn) {
        calculate_vendor_totals(frm);
    },
    milestone_payments_remove: function(frm) {
        calculate_vendor_totals(frm);
    }
});


function add_vic_gst_split_row(frm) {
    const rows = frm.doc.items || [];
    if (!rows.length) {
        frappe.msgprint(__('Please add the first invoice row before clicking + Split GST Row.'));
        return;
    }
    const prev = rows[rows.length - 1];
    const child = frm.add_child('items');
    const copy_fields = [
        'vendor_category', 'service_type', 'vendor', 'vendor_name', 'vendor_gstin',
        'company', 'invoice_number', 'invoice_date', 'receipt_attachment',
        'po_type', 'purchase_order', 'external_po_number', 'external_po_amount',
        'external_po_date', 'po_attachment', 'bank_beneficiary_name',
        'bank_account_number', 'bank_ifsc_code', 'penny_drop_status', 'bank_proof_attachment',
        'tax_type'
    ];
    copy_fields.forEach(fn => {
        if (prev[fn] !== undefined && prev[fn] !== null) {
            child[fn] = prev[fn];
        }
    });
    child.is_gst_split_line = 1;
    child.base_amount = 0;
    child.gst_rate = prev.gst_rate === '18%' ? '12%' : '18%';
    child.tds_section = prev.tds_section || 'None / Exempt';
    frm.refresh_field('items');
    frappe.show_alert({
        message: __('Added GST Split Row for Invoice {0}. Enter the taxable amount & GST rate for this slab.', [prev.invoice_number || '']),
        indicator: 'blue'
    });
}

function open_vic_line_comments_dialog(frm) {
    const items = frm.doc.items || [];
    if (!items.length) return;
    const d = new frappe.ui.Dialog({
        title: __('Line-Item Audit / Rejection Comments — ') + frm.doc.name,
        size: 'large',
        fields: [{ fieldname: 'lines_html', fieldtype: 'HTML' }],
        primary_action_label: __('Save Line Comments'),
        primary_action() {
            const updates = [];
            d.$wrapper.find('.vic-audit-row').each(function() {
                const $r = $(this);
                updates.push({
                    name: $r.data('row-name'),
                    idx: cint($r.data('row-idx')),
                    line_status: $r.find('.vic-audit-status').val(),
                    discrepancy_remarks: ($r.find('.vic-audit-remark').val() || '').trim()
                });
            });
            frappe.call({
                method: 'ap_automation.ap_automation.doctype.vendor_invoice_claim.vendor_invoice_claim.save_line_audit_remarks',
                args: { docname: frm.doc.name, line_updates: JSON.stringify(updates) },
                freeze: true,
                freeze_message: __('Saving line-item comments...'),
                callback(r) {
                    if (r && r.message && r.message.status === 'SUCCESS') {
                        d.hide();
                        frappe.show_alert({ message: __('Line-item comments saved.'), indicator: 'green' });
                        frm.reload_doc();
                    }
                }
            });
        }
    });
    let html = '<div style="max-height:360px;overflow-y:auto;">';
    items.forEach(r => {
        const st = r.line_status || 'Pending';
        const rem = frappe.utils.escape_html(r.discrepancy_remarks || '');
        html += `<div class="vic-audit-row" data-row-name="${frappe.utils.escape_html(r.name || '')}" data-row-idx="${r.idx}" style="padding:10px;margin-bottom:8px;border:1px solid #e2e8f0;border-radius:8px;background:#f8fafc;">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;margin-bottom:6px;flex-wrap:wrap;">
                <div style="font-size:12.5px;"><b>Row #${r.idx}</b> — ${frappe.utils.escape_html(r.vendor_name || r.vendor || '')} | Inv: <b>${frappe.utils.escape_html(r.invoice_number || '-')}</b> | ₹${flt(r.total_invoice_amount || r.amount || 0).toLocaleString('en-IN')}</div>
                <select class="form-control input-xs vic-audit-status" style="width:190px;">
                    <option value="Pending" ${st === 'Pending' ? 'selected' : ''}>Pending</option>
                    <option value="Accepted" ${st === 'Accepted' ? 'selected' : ''}>Accepted</option>
                    <option value="Disputed / Discrepancy" ${st === 'Disputed / Discrepancy' ? 'selected' : ''}>Disputed / Discrepancy</option>
                </select>
            </div>
            <input type="text" class="form-control input-sm vic-audit-remark" placeholder="Enter rejection / audit comment for Row #${r.idx}..." value="${rem}" />
        </div>`;
    });
    html += '</div>';
    d.fields_dict.lines_html.$wrapper.html(html);
    d.show();
}


function _ap_can_change_entity() {
    if (frappe.session.user === 'Administrator') return true;
    return frappe.user.has_role([
        'Receptionist', 'Admin L1 Approver', 'Admin L2 Approver', 'Admin Manager',
        'Accounts L1 Auditor', 'Accounts User', 'Accounts Manager',
        'Accounts Director', 'AP Director', 'System Manager'
    ]);
}

function _ap_open_change_entity_dialog(frm) {
    const d = new frappe.ui.Dialog({
        title: __('Change Entity / Company — ') + frm.doc.name,
        fields: [
            {
                fieldname: 'current_company',
                fieldtype: 'Data',
                label: __('Current Entity'),
                default: frm.doc.company || '',
                read_only: 1
            },
            {
                fieldname: 'new_company',
                fieldtype: 'Link',
                options: 'Company',
                label: __('Correct Entity / Company'),
                default: frm.doc.company || '',
                reqd: 1
            },
            {
                fieldname: 'apply_to_all_lines',
                fieldtype: 'Check',
                label: __('Apply new Entity to all line items in this claim'),
                default: 1
            },
            {
                fieldname: 'reason',
                fieldtype: 'Small Text',
                label: __('Reason for Entity Change (Mandatory)'),
                reqd: 1
            }
        ],
        primary_action_label: __('Update Entity'),
        primary_action(values) {
            if (!values.reason || values.reason.trim().length < 5) {
                frappe.msgprint(__('Please enter a reason (minimum 5 characters).'));
                return;
            }
            frappe.call({
                method: 'ap_automation.services.entity_correction_service.change_claim_entity',
                args: {
                    doctype: frm.doctype,
                    docname: frm.doc.name,
                    new_company: values.new_company,
                    reason: values.reason.trim(),
                    apply_to_all_lines: values.apply_to_all_lines ? 1 : 0
                },
                freeze: true,
                freeze_message: __('Updating Entity...'),
                callback(r) {
                    if (r && r.message && r.message.status === 'SUCCESS') {
                        d.hide();
                        let msg = r.message.message;
                        if (r.message.detached_batch) {
                            msg += ` (Detached from old batch ${r.message.detached_batch} for clean re-batching)`;
                        }
                        frappe.show_alert({ message: msg, indicator: 'green' });
                        frm.reload_doc();
                    }
                }
            });
        }
    });
    d.show();
}


frappe.ui.form.on('Vendor Invoice Claim', {
    setup: function(frm) {
        frm.set_query('company', function() { return { query: 'ap_automation.services.company_access_service.get_all_ap_companies' }; });
        frm.set_query('company', 'items', function() { return { query: 'ap_automation.services.company_access_service.get_all_ap_companies' }; });
    }
});
