// Copyright (c) 2026, Quanti and contributors
// Enterprise Admin Weekly Vendor Claim Client Script (Petty-Cash-Style Multi-Row Architecture)

frappe.ui.form.on('Admin Weekly Vendor Claim', {
    onload: function (frm) {
        frappe.require('/assets/ap_automation/css/ap_automation.css');
        apply_admin_vendor_styles();
        enforce_default_grid_columns(frm);
        frm.set_query('vendor', 'vendor_lines', function () {
            return {
                query: 'ap_automation.ap_automation.doctype.admin_weekly_vendor_claim.admin_weekly_vendor_claim.supplier_query'
            };
        });
        frm.set_query('service_type', 'vendor_lines', function () {
            return {
                filters: {
                    is_active: 1
                }
            };
        });
        frm.set_query('purchase_order', 'vendor_lines', function (doc, cdt, cdn) {
            const row = locals[cdt][cdn];
            const filters = {};
            if (row && row.vendor) {
                filters.vendor = row.vendor;
            }
            if (doc.company) {
                filters.company_entity = doc.company;
            }
            return { filters: filters };
        });
    },

    refresh: function (frm) {
        if (frm.doc.docstatus === 0) {
            frm.enable_save();
            if (frm.page.btn_primary) {
                frm.page.btn_primary.show().removeClass('hide');
            }
        }
        $(frm.wrapper).off('dirty.ap_awvc_save_guard').on('dirty.ap_awvc_save_guard', function() {
            if (frm.doc.docstatus === 0 && frm.page && frm.page.btn_primary) {
                frm.enable_save();
                frm.page.btn_primary.show().removeClass('hide');
            }
        });
        apply_admin_vendor_styles();
        enforce_default_grid_columns(frm);
        frm.set_query('vendor', 'vendor_lines', function () {
            return {
                query: 'ap_automation.ap_automation.doctype.admin_weekly_vendor_claim.admin_weekly_vendor_claim.supplier_query'
            };
        });
        frm.set_query('service_type', 'vendor_lines', function () {
            return {
                filters: {
                    is_active: 1
                }
            };
        });
        frm.set_query('purchase_order', 'vendor_lines', function (doc, cdt, cdn) {
            const row = locals[cdt][cdn];
            const filters = {};
            if (row && row.vendor) {
                filters.vendor = row.vendor;
            }
            if (doc.company) {
                filters.company_entity = doc.company;
            }
            return { filters: filters };
        });
        render_admin_vendor_stepper(frm);
        render_status_guidance_banner(frm);
        render_role_based_action_buttons(frm);
        setup_grid_styling(frm);
        apply_grid_role_permissions(frm);
    if (!frm.is_new() && !['Paid', 'Cancelled', 'Settled'].includes(frm.doc.status || '') && _ap_can_change_entity()) {
        frm.add_custom_button(__('Change Entity / Company'), () => _ap_open_change_entity_dialog(frm), __('Actions'));
    }
        setTimeout(() => bind_custom_grid_uploaders(frm), 300);

        if (window.APExpenseTypeManager) {
            window.APExpenseTypeManager.refreshGridOptions(frm, 'vendor_lines', 'vendor_category', 'Admin Weekly Vendor Claims');
        }

        // Dynamically fetch active statutory TDS sections from AP TDS Master
        frappe.call({
            method: 'ap_automation.services.tds_service.get_all_active_tds_sections',
            callback: function(r) {
                if (r.message && r.message.length) {
                    const opts = r.message.map(m => m.display_label || m.name);
                    if (!opts.includes('None / Exempt')) opts.unshift('None / Exempt');
                    const opt_str = opts.join('\n');
                    frm.set_df_property('vendor_lines', 'tds_section', 'options', opt_str);
                    const grid = frm.get_field('vendor_lines') && frm.get_field('vendor_lines').grid;
                    if (grid) {
                        const df = frappe.meta.get_docfield('Admin Vendor Claim Item', 'tds_section', frm.doc.name);
                        if (df) df.options = opt_str;
                    }
                }
            }
        });

        if (!frm.is_new() && typeof window.APClarificationThread !== 'undefined') {
            window.APClarificationThread.render(frm);
        }
    },

    week_period: function (frm) {
        update_voucher_title(frm);
    },

    validate: function (frm) {
        calculate_grid_totals(frm);
        update_voucher_title(frm);
    }
});

// Statutory TDS Section Rates Lookup
const TDS_SECTION_RATES = {
    'None / Exempt': 0.0,
    '194C - Contractor (1%)': 1.0,
    '194C - Contractor (2%)': 2.0,
    '194C - Company (2%)': 2.0,
    '194J - Technical Fees (2%)': 2.0,
    '194J - Professional/Technical (2%)': 2.0,
    '194J - Professional Fees (10%)': 10.0,
    '194J - Professional (10%)': 10.0,
    '194Q - Purchase of Goods (0.1%)': 0.1,
    '194I - Rent (10%)': 10.0,
    '194I - Rent Land/Building (10%)': 10.0,
    '194I - Rent Plant/Machinery (2%)': 2.0,
    '206AB - Higher Non-Filer (20%)': 20.0,
    '206AB - Non-Filer Higher Rate (20%)': 20.0,
    'None / No TDS (0%)': 0.0
};

function is_accounts_user() {
    return frappe.user.has_role('Accounts User') ||
           frappe.user.has_role('Accounts Manager') ||
           frappe.user.has_role('Accounts Director') ||
           frappe.user.has_role('Accounts L1 Auditor') ||
           frappe.user.has_role('Accounts Auditor') ||
           frappe.user.has_role('System Manager') ||
           frappe.session.user === 'Administrator';
}

function calculate_row_statutory(cdt, cdn) {
    const row = locals[cdt][cdn];
    const base = flt(row.base_amount);
    const gst_rate = flt(row.gst_rate);
    const gst_amount = flt((base * gst_rate) / 100.0, 2);
    const total_inv = flt(base + gst_amount, 2);

    // Automated 50:50 CGST & SGST Split vs Inter-State IGST
    const tax_type = row.tax_type || 'Intra-State (CGST + SGST)';
    let cgst_amt = 0.0;
    let sgst_amt = 0.0;
    let igst_amt = 0.0;

    if (tax_type.indexOf('Inter-State') !== -1 || tax_type.indexOf('IGST') !== -1) {
        igst_amt = gst_amount;
    } else {
        const half_gst = flt(gst_amount / 2.0, 2);
        cgst_amt = half_gst;
        sgst_amt = flt(gst_amount - half_gst, 2);
    }

    let tds_rate = 0.0;
    if (row.tds_section && TDS_SECTION_RATES[row.tds_section] !== undefined) {
        tds_rate = TDS_SECTION_RATES[row.tds_section];
    } else if (row.tds_section) {
        const m = (row.tds_section || '').match(/\((\d+(?:\.\d+)?)\s*%\)/);
        tds_rate = m ? flt(m[1]) : flt(row.tds_rate);
    } else if (row.tds_rate) {
        tds_rate = flt(row.tds_rate);
    }
    const tds_amount = flt((base * tds_rate) / 100.0, 2);
    const adv_amt = flt(row.advance_amount || 0);
    const adj_amt = flt(row.adjustment_amount || 0);
    const net_pay = flt(Math.max(total_inv - tds_amount - adv_amt - adj_amt, 0), 2);

    frappe.model.set_value(cdt, cdn, 'tax_type', tax_type);
    frappe.model.set_value(cdt, cdn, 'cgst_amount', cgst_amt);
    frappe.model.set_value(cdt, cdn, 'sgst_amount', sgst_amt);
    frappe.model.set_value(cdt, cdn, 'igst_amount', igst_amt);
    frappe.model.set_value(cdt, cdn, 'gst_amount', gst_amount);
    frappe.model.set_value(cdt, cdn, 'total_invoice_amount', total_inv);
    frappe.model.set_value(cdt, cdn, 'tds_rate', tds_rate);
    frappe.model.set_value(cdt, cdn, 'tds_amount', tds_amount);
    frappe.model.set_value(cdt, cdn, 'amount', net_pay);
}

// --------------------------------------------------------------------------------------
// CHILD TABLE ROW CONTROLLER (ADMIN VENDOR CLAIM ITEM)
// --------------------------------------------------------------------------------------
frappe.ui.form.on('Admin Vendor Claim Item', {
    is_gst_split_line: function (frm, cdt, cdn) {
        const row = locals[cdt][cdn];
        if (!cint(row.is_gst_split_line)) return;
        const rows = frm.doc.vendor_lines || [];
        const cur_idx = rows.findIndex(r => r.name === row.name);
        if (cur_idx <= 0) return;
        const prev = rows[cur_idx - 1];
        const copy_fields = [
            'vendor_category', 'service_type', 'vendor', 'vendor_name',
            'company', 'invoice_number', 'invoice_date', 'receipt_attachment',
            'po_type', 'purchase_order', 'external_po_number', 'external_po_amount',
            'external_po_date', 'po_attachment', 'bank_beneficiary_name',
            'bank_account_number', 'bank_ifsc_code', 'penny_drop_status', 'bank_proof_attachment'
        ];
        copy_fields.forEach(fn => {
            if (!row[fn] && prev[fn]) {
                frappe.model.set_value(cdt, cdn, fn, prev[fn]);
            }
        });
        frm.refresh_field('vendor_lines');
    },
    po_type: function (frm, cdt, cdn) {
        const row = locals[cdt][cdn];
        if (row.po_type === 'Without PO') {
            if (row.purchase_order) frappe.model.set_value(cdt, cdn, 'purchase_order', '');
            if (row.external_po_number) frappe.model.set_value(cdt, cdn, 'external_po_number', '');
            if (row.external_po_amount) frappe.model.set_value(cdt, cdn, 'external_po_amount', 0);
            if (row.external_po_date) frappe.model.set_value(cdt, cdn, 'external_po_date', '');
        } else if (row.po_type === 'With PO') {
            if (row.external_po_number) frappe.model.set_value(cdt, cdn, 'external_po_number', '');
            if (row.external_po_amount) frappe.model.set_value(cdt, cdn, 'external_po_amount', 0);
            if (row.external_po_date) frappe.model.set_value(cdt, cdn, 'external_po_date', '');
        } else if (row.po_type === 'External / Email PO (Not in System)') {
            if (row.purchase_order) frappe.model.set_value(cdt, cdn, 'purchase_order', '');
        }
        frm.refresh_field('vendor_lines');
        setTimeout(() => bind_custom_grid_uploaders(frm), 200);
    },

    purchase_order: function (frm, cdt, cdn) {
        const row = locals[cdt][cdn];
        if (row.purchase_order && row.po_type !== 'With PO') {
            frappe.model.set_value(cdt, cdn, 'po_type', 'With PO');
        }
    },

    external_po_number: function (frm, cdt, cdn) {
        const row = locals[cdt][cdn];
        const ext_po = (row.external_po_number || '').trim();
        if (!ext_po) return;

        if (row.po_type !== 'External / Email PO (Not in System)') {
            frappe.model.set_value(cdt, cdn, 'po_type', 'External / Email PO (Not in System)');
        }
        if (!row.vendor) return;

        frappe.call({
            method: 'ap_automation.ap_automation.doctype.admin_weekly_vendor_claim.admin_weekly_vendor_claim.get_external_po_history',
            args: {
                vendor: row.vendor,
                external_po_number: ext_po,
                current_claim: frm.doc.name || 'NEW'
            },
            callback: function (r) {
                if (r.message && r.message.found_prior) {
                    const info = r.message;
                    if (!flt(row.external_po_amount) && flt(info.external_po_amount) > 0) {
                        frappe.model.set_value(cdt, cdn, 'external_po_amount', info.external_po_amount);
                    }
                    if (!row.external_po_date && info.external_po_date) {
                        frappe.model.set_value(cdt, cdn, 'external_po_date', info.external_po_date);
                    }
                    if (!row.po_attachment && info.po_attachment) {
                        frappe.model.set_value(cdt, cdn, 'po_attachment', info.po_attachment);
                        setTimeout(() => bind_custom_grid_uploaders(frm), 200);
                    }
                    frappe.show_alert({
                        message: __(
                            'External PO <b>{0}</b> found in prior records: Contracted Value INR {1}, Previously Billed INR {2}, Remaining INR {3}.',
                            [
                                ext_po,
                                format_inr(info.external_po_amount),
                                format_inr(info.prior_billed),
                                format_inr(info.remaining_balance)
                            ]
                        ),
                        indicator: info.remaining_balance > 0 ? 'green' : 'orange'
                    }, 8);
                }
            }
        });
    },

    vendor_category: function (frm, cdt, cdn) {
        if (window.APExpenseTypeManager) {
            window.APExpenseTypeManager.handleGridAddPrompt(frm, cdt, cdn, 'vendor_category', 'Admin Weekly Vendor Claims');
        }
    },
    service_type: function (frm, cdt, cdn) {
        const row = locals[cdt][cdn];
        if (row.service_type) {
            frappe.db.get_value('AP Service Type Master', row.service_type, 'default_tds_section').then(r => {
                if (r.message && r.message.default_tds_section && (!row.tds_section || row.tds_section === 'None / Exempt')) {
                    frappe.model.set_value(cdt, cdn, 'tds_section', r.message.default_tds_section);
                    calculate_row_statutory(cdt, cdn);
                    calculate_grid_totals(frm);
                }
            });
        }
    },

    tax_type: function (frm, cdt, cdn) {
        calculate_row_statutory(cdt, cdn);
        calculate_grid_totals(frm);
    },

    base_amount: function (frm, cdt, cdn) {
        calculate_row_statutory(cdt, cdn);
        calculate_grid_totals(frm);
    },

    gst_rate: function (frm, cdt, cdn) {
        calculate_row_statutory(cdt, cdn);
        calculate_grid_totals(frm);
    },

    tds_section: function (frm, cdt, cdn) {
        calculate_row_statutory(cdt, cdn);
        calculate_grid_totals(frm);
    },
    advance_amount: function (frm, cdt, cdn) {
        calculate_row_statutory(cdt, cdn);
        calculate_grid_totals(frm);
    },
    adjustment_amount: function (frm, cdt, cdn) {
        calculate_row_statutory(cdt, cdn);
        calculate_grid_totals(frm);
    },

    amount: function (frm, cdt, cdn) {
        calculate_grid_totals(frm);
    },

    vendor: function (frm, cdt, cdn) {
        const row = locals[cdt][cdn];
        if (!row.vendor) {
            frappe.model.set_value(cdt, cdn, 'vendor_name', '');
            frappe.model.set_value(cdt, cdn, 'bank_beneficiary_name', '');
            frappe.model.set_value(cdt, cdn, 'bank_account_number', '');
            frappe.model.set_value(cdt, cdn, 'bank_ifsc_code', '');
            frappe.model.set_value(cdt, cdn, 'penny_drop_status', '');
            frappe.model.set_value(cdt, cdn, 'bank_proof_attachment', '');
            setTimeout(() => bind_custom_grid_uploaders(frm), 200);
            return;
        }

        frappe.call({
            method: 'ap_automation.ap_automation.doctype.admin_weekly_vendor_claim.admin_weekly_vendor_claim.get_supplier_bank_info',
            args: { supplier: row.vendor },
            callback: function (r) {
                if (r.message) {
                    const data = r.message;
                    if (data.disabled) {
                        frappe.msgprint({
                            title: __('Disabled Supplier'),
                            indicator: 'red',
                            message: __('Supplier <b>{0}</b> is marked as disabled in ERPNext.', [row.vendor])
                        });
                        frappe.model.set_value(cdt, cdn, 'vendor', '');
                        return;
                    }
                    frappe.model.set_value(cdt, cdn, 'vendor_name', data.supplier_name || row.vendor);
                    frappe.model.set_value(cdt, cdn, 'bank_beneficiary_name', data.bank_beneficiary_name || data.supplier_name);
                    frappe.model.set_value(cdt, cdn, 'bank_account_number', data.bank_account_number || '');
                    frappe.model.set_value(cdt, cdn, 'bank_ifsc_code', data.bank_ifsc_code || '');
                    frappe.model.set_value(cdt, cdn, 'penny_drop_status', data.penny_drop_status || 'UNVERIFIED');
                    if (data.bank_proof_attachment) {
                        frappe.model.set_value(cdt, cdn, 'bank_proof_attachment', data.bank_proof_attachment);
                    }
                    setTimeout(() => bind_custom_grid_uploaders(frm), 200);
                }
            }
        });
    },

    receipt_attachment: function (frm, cdt, cdn) {
        setTimeout(() => bind_custom_grid_uploaders(frm), 200);
    },

    bank_proof_attachment: function (frm, cdt, cdn) {
        setTimeout(() => bind_custom_grid_uploaders(frm), 200);
    },

    po_attachment: function (frm, cdt, cdn) {
        setTimeout(() => bind_custom_grid_uploaders(frm), 200);
    },

    vendor_lines_add: function (frm, cdt, cdn) {
        const row = locals[cdt][cdn];
        if (row) {
            if (!row.company) {
                frappe.model.set_value(cdt, cdn, 'company', frm.doc.company || frappe.defaults.get_user_default("Company") || "");
            }
            if (!row.po_type) {
                frappe.model.set_value(cdt, cdn, 'po_type', 'Without PO');
            }
        }
        calculate_grid_totals(frm);
        update_voucher_title(frm);
        setTimeout(() => bind_custom_grid_uploaders(frm), 300);
    },

    vendor_lines_remove: function (frm) {
        calculate_grid_totals(frm);
        update_voucher_title(frm);
        setTimeout(() => bind_custom_grid_uploaders(frm), 300);
    }
});

// --------------------------------------------------------------------------------------
// 1. CALCULATE GRID TOTALS & TITLE
// --------------------------------------------------------------------------------------
function calculate_grid_totals(frm) {
    let total_base = 0.0;
    let total_gst = 0.0;
    let total_tds = 0.0;
    let total_net = 0.0;
    const lines = frm.doc.vendor_lines || [];

    lines.forEach(row => {
        total_base += flt(row.base_amount);
        total_gst += flt(row.gst_amount);
        total_tds += flt(row.tds_amount);
        total_net += flt(row.amount);
    });

    frm.set_value('total_lines', lines.length);
    frm.set_value('total_base_amount', flt(total_base, 2));
    frm.set_value('total_gst_amount', flt(total_gst, 2));
    frm.set_value('total_tds_amount', flt(total_tds, 2));
    frm.set_value('total_amount', flt(total_net, 2));
}

function update_voucher_title(frm) {
    const period = frm.doc.week_period || 'Weekly Claim';
    const count = (frm.doc.vendor_lines || []).length;
    frm.set_value('claim_title', `Admin Vendor Expenses — ${period} (${count} Bills)`);
}

function format_inr(val) {
    return Number(val || 0).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

// --------------------------------------------------------------------------------------
// 2. 6-STAGE VISUAL STEPPER (PETTY CASH LIFECYCLE)
// --------------------------------------------------------------------------------------
function render_admin_vendor_stepper(frm) {
    if (!frm.fields_dict['sb_header'] || !frm.fields_dict['sb_header'].wrapper) return;

    const existing = document.getElementById('admin-vendor-flow-stepper');
    if (existing) existing.remove();

    const status = frm.doc.status || 'Draft';
    let active_step = 1;

    if (status === 'Pending Admin L1') active_step = 2;
    else if (status === 'Pending Admin L2') active_step = 3;
    else if (status === 'Pending Accounts L1 Review' || status === 'Pending Accounts Review') active_step = 4;
    else if (status === 'Pending Accounts L2 Approval' || status === 'Approved for Payment' || status === 'Queued in Batch' || status === 'Queued for Payment Release') active_step = 5;
    else if (status === 'Paid') active_step = 6;

    const is_rejected = status === 'Rejected' || status === 'Disputed';

    const steps = [
        { num: 1, title: 'Bill Entry', icon: '📝', desc: 'Receptionist' },
        { num: 2, title: 'Admin L1', icon: '👤', desc: 'Lead Review' },
        { num: 3, title: 'Admin L2', icon: '👥', desc: 'Operations Head' },
        { num: 4, title: 'Accounts L1', icon: '🔍', desc: 'Tax & Compliance' },
        { num: 5, title: 'Accounts L2', icon: '⭐', desc: 'Payout Sanction' },
        { num: 6, title: 'Paid', icon: '💳', desc: 'Bank Disbursed' }
    ];

    let html = `<div id="admin-vendor-flow-stepper" class="ap-stepper-container">`;

    steps.forEach((step, idx) => {
        let state_class = 'step-pending';
        if (step.num < active_step) state_class = 'step-completed';
        else if (step.num === active_step) state_class = is_rejected ? 'step-error' : 'step-active';

        html += `
            <div class="ap-step-card ${state_class}">
                <div class="step-badge">${step.num < active_step ? '✓' : step.num}</div>
                <div class="step-info">
                    <div class="step-title">${step.icon} ${step.title}</div>
                    <div class="step-sub">${step.desc}</div>
                </div>
            </div>
        `;
        if (idx < steps.length - 1) {
            html += `<div class="ap-step-connector ${step.num < active_step ? 'line-completed' : ''}"></div>`;
        }
    });

    html += `</div>`;
    $(frm.fields_dict['sb_header'].wrapper).prepend(html);
}

// --------------------------------------------------------------------------------------
// 3. STATUS GUIDANCE & RETURN ALERT BANNERS
// --------------------------------------------------------------------------------------
function render_status_guidance_banner(frm) {
    if (!frm.fields_dict['sb_header'] || !frm.fields_dict['sb_header'].wrapper) return;

    const existing = document.getElementById('admin-vendor-status-banner');
    if (existing) existing.remove();

    const status = frm.doc.status || 'Draft';
    const amount_str = format_inr(frm.doc.total_amount);
    const base_str = format_inr(frm.doc.total_base_amount);
    const gst_str = format_inr(frm.doc.total_gst_amount);
    const tds_str = format_inr(frm.doc.total_tds_amount);
    let cfg = null;

    if (frm.doc.admin_rejection_reason && (status === 'Draft' || status === 'Pending Admin L1' || status === 'Pending Admin L2')) {
        cfg = {
            class: 'banner-rejected',
            icon: '↩️',
            title: `Returned for Correction (${status}) — Origin: ${frm.doc.return_origin_stage || 'Reviewer'}`,
            message: `<b>Feedback:</b> ${frm.doc.admin_rejection_reason}. Please rectify the affected line items. Use <b>🚀 Resubmit Directly</b> to return straight to the reviewer once corrected.`
        };
    } else if (status === 'Draft') {
        cfg = {
            class: 'banner-draft',
            icon: '📝',
            title: 'Weekly Vendor Expenses Sheet (Draft)',
            message: 'Add vendor expense lines, select Company entity per row, attach bill proofs via <b>📷 Add Photo</b>, and submit to Admin L1 Lead.'
        };
    } else if (status === 'Pending Admin L1') {
        cfg = {
            class: 'banner-submitted',
            icon: '⏳',
            title: 'Stage 1: Awaiting Admin Team Lead (L1) Review',
            message: `Weekly voucher for <b>₹ ${amount_str}</b> (${frm.doc.total_lines || 0} bills) submitted by <b>${frm.doc.prepared_by || 'Admin'}</b> is under operational review.`
        };
    } else if (status === 'Pending Admin L2') {
        cfg = {
            class: 'banner-submitted',
            icon: '👥',
            title: 'Stage 2: Awaiting Admin Department Head (L2) Sign-Off',
            message: `Admin L1 (<b>${frm.doc.admin_l1_approver || 'L1 Lead'}</b>) approved. Awaiting Head of Administration sign-off.`
        };
    } else if (status === 'Pending Accounts L1 Review' || status === 'Pending Accounts Review') {
        cfg = {
            class: 'banner-submitted',
            icon: '🔍',
            title: 'Stage 3: Accounts L1 Audit (Tax & Compliance Verification)',
            message: `Admin approvals complete. Assigned to <b>${frm.doc.designated_approver || 'Accounts L1'}</b>. Verifies GST rates, computes statutory TDS per row, checks vendor bank proofs, and clears audit.`
        };
    } else if (status === 'Pending Accounts L2 Approval' || status === 'Approved for Payment') {
        cfg = {
            class: 'banner-approved',
            icon: '⭐',
            title: 'Stage 4: Audited & Awaiting Accounts L2 Sanction',
            message: `Accounts L1 verified <b>₹ ${amount_str}</b>. Assigned to <b>${frm.doc.designated_approver || 'Accounts L2'}</b> for final financial payout authorization.`
        };
    } else if (status === 'Queued for Payment Release' || status === 'Queued in Batch') {
        cfg = {
            class: 'banner-approved',
            icon: '🔐',
            title: 'Stage 5: Sanctioned & Queued for Payment Release',
            message: `Accounts L2 sanctioned payout (Batch: <b>${frm.doc.batch_id || 'Queued'}</b>). Ready for Payment Releaser bank disbursement.`
        };
    } else if (status === 'Paid') {
        cfg = {
            class: 'banner-paid',
            icon: '💳',
            title: 'Payout Settled & Disbursed via Bank',
            message: `Bank payment disbursed successfully. UTR Reference: <b>${frm.doc.disbursement_utr || 'Settled'}</b>.`
        };
    }

    if (cfg) {
        const banner_html = `
            <div id="admin-vendor-status-banner" class="ap-status-banner ${cfg.class}">
                <div class="banner-icon">${cfg.icon}</div>
                <div class="banner-content">
                    <div class="banner-title">${cfg.title}</div>
                    <div class="banner-sub">${cfg.message}</div>
                    <div style="margin-top:6px; font-size:11px; opacity:0.85;">
                        <span>Base: <b>₹ ${base_str}</b></span> &nbsp;|&nbsp; 
                        <span>GST: <b>₹ ${gst_str}</b></span> &nbsp;|&nbsp; 
                        <span>TDS: <b style="color:#b91c1c;">-₹ ${tds_str}</b></span>
                    </div>
                </div>
                <div class="banner-stat">
                    <div class="stat-label">Net Payable</div>
                    <div class="stat-val">₹ ${amount_str}</div>
                </div>
            </div>
        `;
        $(frm.fields_dict['sb_header'].wrapper).prepend(banner_html);
    }
}

// --------------------------------------------------------------------------------------
// 4. ROLE-BASED ACTION BUTTONS & LIFECYCLE HOOKS
// --------------------------------------------------------------------------------------
function render_role_based_action_buttons(frm) {
    frm.clear_custom_buttons();

    if (frm.is_new()) return;

    const status = frm.doc.status || 'Draft';

    // 1. Download Weekly Excel Sheet (Available in all states)
    frm.add_custom_button(__('📥 Download Weekly Excel'), function () {
        const url = `/api/method/ap_automation.ap_automation.doctype.admin_weekly_vendor_claim.admin_weekly_vendor_claim.generate_weekly_excel_download?docname=${encodeURIComponent(frm.doc.name)}`;
        window.open(url, '_blank');
    }).addClass('btn-secondary');

    // 2. View Receipt Gallery (Available in all states)
    frm.add_custom_button(__('📁 View Receipt Gallery'), function () {
        open_admin_receipt_gallery(frm, 0);
    }).addClass('btn-secondary');

    // 2B. Download Files in Separate Folders (Bills & Bank Details)
    frm.add_custom_button(__('📦 All Files (Bills + Bank Folders)'), function () {
        window.open(`/api/method/ap_automation.services.attachment_service.download_all_claim_attachments_zip?doctype=${encodeURIComponent(frm.doctype)}&docname=${encodeURIComponent(frm.doc.name)}&folder_filter=all`, '_blank');
    }, __('Download Files'));
    frm.add_custom_button(__('🧾 Bills Folder Only'), function () {
        window.open(`/api/method/ap_automation.services.attachment_service.download_all_claim_attachments_zip?doctype=${encodeURIComponent(frm.doctype)}&docname=${encodeURIComponent(frm.doc.name)}&folder_filter=bills`, '_blank');
    }, __('Download Files'));
    frm.add_custom_button(__('🏦 Bank Details Folder Only'), function () {
        window.open(`/api/method/ap_automation.services.attachment_service.download_all_claim_attachments_zip?doctype=${encodeURIComponent(frm.doctype)}&docname=${encodeURIComponent(frm.doc.name)}&folder_filter=bank_details`, '_blank');
    }, __('Download Files'));

    // Fast-Track Resubmission Button (When voucher was returned from Accounts or Director)
    const is_returned_vendor = [
        'Rejected', 'Returned to Reception', 'Returned to Custodian', 'Returned', 'Disputed', 'Returned for Correction'
    ].includes(status) || (status && status.startsWith('Returned'));

    if (frm.doc.return_origin_stage && (['Draft', 'Pending Admin L1', 'Pending Admin L2'].includes(status) || is_returned_vendor)) {
        const target_label = frm.doc.return_origin_stage === 'Pending Accounts Review' ? 'Accounts Review' :
                             frm.doc.return_origin_stage === 'Approved for Payment' ? 'Director Sanction' : frm.doc.return_origin_stage;

        frm.add_custom_button(__('🚀 Resubmit to ') + target_label, function () {
            frappe.confirm(
                __('Fast-track this corrected voucher directly back to <b>{0}</b> without repeating earlier approval stages?', [target_label]),
                function () {
                    frappe.call({
                        method: 'ap_automation.ap_automation.doctype.admin_weekly_vendor_claim.admin_weekly_vendor_claim.resubmit_corrected_voucher',
                        args: { docname: frm.doc.name },
                        freeze: true,
                        freeze_message: __('Resubmitting directly to reviewer...'),
                        callback: function (r) {
                            if (r.message) {
                                frappe.show_alert({ message: r.message.message, indicator: 'green' });
                                frm.reload_doc();
                            }
                        }
                    });
                }
            );
        }).addClass('btn-primary').css({ 'background-color': '#059669', 'color': '#ffffff', 'font-weight': '700' });
    }

    // 3. Stage-Specific Transitions
    if (status === 'Draft' || is_returned_vendor) {
        const btn_text = is_returned_vendor ? __('🚀 Resubmit to Admin L1') : __('🚀 Submit to Admin L1');
        frm.add_custom_button(btn_text, function () {
            const missing_ext = [];
            (frm.doc.vendor_lines || []).forEach((row, idx) => {
                if (row.po_type === 'External / Email PO (Not in System)') {
                    const row_no = row.idx || (idx + 1);
                    const errs = [];
                    if (!(row.external_po_number || '').trim()) errs.push('Manual / Email PO Number');
                    if (flt(row.external_po_amount) <= 0) errs.push('External PO Value Before GST (INR)');
                    if (!row.po_attachment) errs.push('PO / Approval Attachment (PO copy)');
                    if (errs.length) {
                        missing_ext.push(`Row #${row_no} (${row.vendor_name || row.vendor || 'Vendor'}): ${errs.join(', ')}`);
                    }
                }
            });
            if (missing_ext.length) {
                frappe.msgprint({
                    title: __('External / Email PO Details Required'),
                    indicator: 'red',
                    message: __('Please complete the following mandatory External PO fields before submitting:<br><br>') + missing_ext.join('<br>')
                });
                return;
            }
            frappe.confirm(
                __('Are you sure you want to submit this weekly claim voucher to Admin L1 Review?'),
                function () {
                    call_workflow_method(frm, 'submit_to_admin_l1');
                }
            );
        }).addClass('btn-primary').css({ 'background-color': '#16a34a', 'color': '#ffffff', 'font-weight': '700' });
    }

    if (status === 'Pending Admin L1') {
        frm.add_custom_button(__('✅ Approve (Admin L1)'), function () {
            frappe.confirm(
                __('Approve this weekly voucher and forward to Admin L2 (Operations Head)?'),
                function () {
                    call_workflow_method(frm, 'approve_admin_l1');
                }
            );
        }).addClass('btn-success').css({ 'font-weight': '700' });

        frm.add_custom_button(__('↩️ Return / Reject Voucher'), function () {
            open_rejection_modal(frm, ['Draft']);
        }).addClass('btn-danger');
    }

    if (status === 'Pending Admin L2') {
        frm.add_custom_button(__('✅ Approve (Admin L2)'), function () {
            frappe.confirm(
                __('Sign off and dispatch this weekly voucher to Accounts Audit?'),
                function () {
                    call_workflow_method(frm, 'approve_admin_l2');
                }
            );
        }).addClass('btn-success').css({ 'font-weight': '700' });

        frm.add_custom_button(__('↩️ Return / Reject Voucher'), function () {
            open_rejection_modal(frm, ['Draft', 'Pending Admin L1']);
        }).addClass('btn-danger');
    }

    if (status === 'Pending Accounts L1 Review' || status === 'Pending Accounts Review') {
        frm.add_custom_button(__('✅ Clear Accounts L1 Audit'), function () {
            frappe.confirm(
                __('Confirm accounts verification, GST/TDS tax calculations, and forward to Accounts L2 for payout sanction?'),
                function () {
                    call_workflow_method(frm, 'approve_accounts_l1');
                }
            );
        }).addClass('btn-success').css({ 'font-weight': '700' });

        frm.add_custom_button(__('↩️ Return / Reject Voucher'), function () {
            open_rejection_modal(frm, ['Draft', 'Pending Admin L1', 'Pending Admin L2']);
        }).addClass('btn-danger');
    }

    if (status === 'Pending Accounts L2 Approval' || status === 'Approved for Payment') {
        frm.add_custom_button(__('⭐ Sanction Payout (Accounts L2)'), function () {
            frappe.confirm(
                __('Authorize Accounts L2 payout sanction of <b>₹ {0}</b>?', [format_inr(frm.doc.total_amount)]),
                function () {
                    call_workflow_method(frm, 'approve_accounts_l2');
                }
            );
        }).addClass('btn-primary').css({ 'background-color': '#4f46e5', 'color': '#ffffff', 'font-weight': '700' });

        frm.add_custom_button(__('↩️ Return / Reject Voucher'), function () {
            open_rejection_modal(frm, ['Pending Accounts L1 Review', 'Pending Admin L2', 'Pending Admin L1', 'Draft']);
        }).addClass('btn-danger');
    }

    if (status === 'Queued for Payment Release' || status === 'Queued in Batch') {
        frm.add_custom_button(__('💳 Disburse & Stamp UTR'), function () {
            frappe.prompt(
                [
                    {
                        fieldname: 'utr_number',
                        fieldtype: 'Data',
                        label: __('Bank UTR Reference Number'),
                        reqd: 0,
                        description: __('Leave blank to generate automatic BANK timestamp UTR.')
                    }
                ],
                function (values) {
                    frappe.call({
                        method: 'ap_automation.ap_automation.doctype.admin_weekly_vendor_claim.admin_weekly_vendor_claim.disburse_payment',
                        args: {
                            docname: frm.doc.name,
                            utr_number: values.utr_number || null
                        },
                        freeze: true,
                        freeze_message: __('Disbursing payout...'),
                        callback: function (r) {
                            if (r.message) {
                                frappe.show_alert({ message: r.message.message, indicator: 'green' });
                                frm.reload_doc();
                            }
                        }
                    });
                },
                __('Bank Disbursement Confirmation'),
                __('Disburse Payment')
            );
        }).addClass('btn-primary').css({ 'background-color': '#0284c7', 'color': '#ffffff', 'font-weight': '700' });
    }

    // POST-DIRECTOR APPROVAL: Official IDFC Bank Bulk Disbursal Template (.xlsx)
    if (['Queued for Payment Release', 'Queued in Batch', 'Approved for Payment', 'Paid'].includes(status)) {
        frm.add_custom_button(__('🏛️ IDFC Bank Disbursal Excel (.xlsx)'), function () {
            window.open(`/api/method/ap_automation.services.idfc_bank_excel_generator.download_idfc_admin_weekly_excel?voucher_name=${encodeURIComponent(frm.doc.name)}`, '_blank');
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

    // Maker-Checker: Payment Release Action
    if (['Queued for Payment Release', 'Queued in Batch', 'Approved for Payment'].includes(status)) {
        const is_release_sent = frm.doc.payment_release_notified === 1;

        if (!is_release_sent) {
            frm.add_custom_button(__('📤 Payment Release'), function () {
                frappe.confirm(
                    __('Have you uploaded the IDFC Excel disbursal file to the IDFC Netbanking Corporate Portal?<br><br>Click <b>Yes</b> to notify the designated <b>Payment Releaser (AP Director)</b> to authorize and release payment.'),
                    function () {
                        frappe.call({
                            method: 'ap_automation.ap_automation.doctype.admin_weekly_vendor_claim.admin_weekly_vendor_claim.trigger_payment_release_notification',
                            args: {
                                docname: frm.doc.name
                            },
                            freeze: true,
                            freeze_message: __('Dispatching Payment Release notification to AP Director...'),
                            callback: function (r) {
                                if (r.message && r.message.status === 'SUCCESS') {
                                    frappe.show_alert({
                                        message: __('📤 ' + r.message.message),
                                        indicator: 'green'
                                    }, 7);
                                    frm.reload_doc();
                                }
                            }
                        });
                    }
                );
            }).addClass('btn-primary').css({
                'background-color': '#0284c7',
                'border-color': '#0369a1',
                'color': '#ffffff',
                'font-weight': '700'
            });
        } else {
            frm.add_custom_button(__('✓ Payment Release Sent'), function () {
                frappe.msgprint(__('Payment Release notification has already been sent to the designated AP Director for this company.'));
            }).addClass('btn-default').css({
                'background-color': '#f0fdf4',
                'border-color': '#86efac',
                'color': '#166534',
                'font-weight': '700'
            });
        }
    }
}

function call_workflow_method(frm, method_name) {
    frappe.call({
        method: `ap_automation.ap_automation.doctype.admin_weekly_vendor_claim.admin_weekly_vendor_claim.${method_name}`,
        args: { docname: frm.doc.name },
        freeze: true,
        freeze_message: __('Processing workflow action...'),
        callback: function (r) {
            if (r.message) {
                frappe.show_alert({ message: r.message.message, indicator: 'green' });
                frm.reload_doc();
            }
        }
    });
}

// --------------------------------------------------------------------------------------
// 5. NON-SILENT REJECTION & RETURN MODAL
// --------------------------------------------------------------------------------------
function open_rejection_modal(frm, return_targets) {
    const d = new frappe.ui.Dialog({
        title: __('Return / Reject Weekly Voucher — ') + frm.doc.name,
        fields: [
            {
                fieldname: 'return_to',
                fieldtype: 'Select',
                label: __('Return Voucher To'),
                options: return_targets.join('\n'),
                default: return_targets[0],
                reqd: 1
            },
            {
                fieldname: 'reason_code',
                fieldtype: 'Select',
                label: __('Discrepancy Category'),
                options: [
                    'Missing Bill / Proof PDF',
                    'Bank Details Mismatch',
                    'GST / Tax Invoicing Issue',
                    'TDS Section or Rate Discrepancy',
                    'Invoice Rate Discrepancy',
                    'Vendor Duplicate Entry',
                    'Company Entity Selection Error',
                    'Other Operational Discrepancy'
                ].join('\n'),
                default: 'Missing Bill / Proof PDF',
                reqd: 1
            },
            {
                fieldname: 'remarks',
                fieldtype: 'Small Text',
                label: __('Overall Return / Rejection Remarks (Min 10 characters)'),
                reqd: 1,
                description: __('State exactly what the submitter needs to rectify.')
            },
            {
                fieldname: 'sb_line_rej',
                fieldtype: 'Section Break',
                label: __('Line-Item Rejection Comments (Optional — tick specific vendor rows to flag & comment)')
            },
            {
                fieldname: 'line_rejection_html',
                fieldtype: 'HTML'
            }
        ],
        primary_action_label: __('Return Voucher'),
        primary_action: function (values) {
            if (!values.remarks || values.remarks.trim().length < 10) {
                frappe.msgprint({
                    title: __('Insufficient Remarks'),
                    indicator: 'red',
                    message: __('Please enter detailed remarks (minimum 10 characters).')
                });
                return;
            }

            const line_rejections = [];
            d.$wrapper.find('.ap-line-rej-row').each(function () {
                const $el = $(this);
                if ($el.find('.ap-line-rej-chk').is(':checked')) {
                    line_rejections.push({
                        name: $el.data('row-name'),
                        idx: cint($el.data('row-idx')),
                        comment: ($el.find('.ap-line-rej-txt').val() || '').trim()
                    });
                }
            });

            frappe.call({
                method: 'ap_automation.ap_automation.doctype.admin_weekly_vendor_claim.admin_weekly_vendor_claim.reject_or_return',
                args: {
                    docname: frm.doc.name,
                    reason_code: values.reason_code,
                    remarks: values.remarks,
                    return_to: values.return_to,
                    line_rejections: JSON.stringify(line_rejections)
                },
                freeze: true,
                freeze_message: __('Logging return...'),
                callback: function (r) {
                    d.hide();
                    if (r.message) {
                        frappe.show_alert({ message: r.message.message, indicator: 'orange' });
                        frm.reload_doc();
                    }
                }
            });
        }
    });
    const _vlines = frm.doc.vendor_lines || [];
    if (_vlines.length && d.fields_dict.line_rejection_html) {
        let html = '<div style="max-height:220px;overflow-y:auto;border:1px solid #e2e8f0;border-radius:8px;padding:8px;background:#f8fafc;">';
        _vlines.forEach(r => {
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
        d.$wrapper.on('change', '.ap-line-rej-chk', function () {
            const $row = $(this).closest('.ap-line-rej-row');
            const $inp = $row.find('.ap-line-rej-txt');
            if ($(this).is(':checked')) { $inp.slideDown(100).focus(); } else { $inp.slideUp(100); }
        });
    }
    d.show();
}

// --------------------------------------------------------------------------------------
// 6. RBAC PERMISSION ENFORCEMENT ON GRID
// --------------------------------------------------------------------------------------
function apply_grid_role_permissions(frm) {
    if (!frm.fields_dict['vendor_lines'] || !frm.fields_dict['vendor_lines'].grid) return;
    const grid = frm.fields_dict['vendor_lines'].grid;
    const is_acc = is_accounts_user();

    // Accounts L1 and Accounts Director can configure/edit GST Rate, TDS Section, Line Status
    // Non-accounts users cannot edit statutory tax fields
    const safe_toggle_enable = (fieldname, enable) => {
        try {
            if (grid.docfields && grid.docfields.some(d => d.fieldname === fieldname)) {
                grid.toggle_enable(fieldname, enable);
            }
        } catch (e) {
            console.warn(`[AdminWeekly] Could not toggle enable for ${fieldname}:`, e);
        }
    };

    // Allow Receptionist, Admin, Accounts, Payment Releaser full editing access to line items
    safe_toggle_enable('gst_rate', true);
    safe_toggle_enable('tax_type', true);
    safe_toggle_enable('tds_section', true);
    safe_toggle_enable('service_type', true);
    safe_toggle_enable('line_status', true);
    safe_toggle_enable('discrepancy_remarks', true);
    safe_toggle_enable('bank_proof_attachment', true);
    safe_toggle_enable('po_type', true);
    safe_toggle_enable('purchase_order', true);
    safe_toggle_enable('external_po_number', true);
    safe_toggle_enable('external_po_amount', true);
    safe_toggle_enable('external_po_date', true);
    safe_toggle_enable('po_attachment', true);
    safe_toggle_enable('is_gst_split_line', true);

    // Add "+ Split GST Row" helper button right next to "Add row" in Draft / Returned
    const editable_st = ['Draft', 'Returned to Reception', 'Returned', 'Returned for Correction', ''];
    if (editable_st.includes(frm.doc.status || 'Draft') && grid.wrapper) {
        setTimeout(() => {
            const $btns = grid.wrapper.find('.grid-buttons');
            if ($btns.length && !$btns.find('.btn-split-gst-row').length) {
                $('<button type="button" class="btn btn-xs btn-default btn-split-gst-row" style="margin-left:6px;border:1px solid #0284c7;color:#0369a1;font-weight:600;">+ Split GST Row</button>')
                    .on('click', () => add_awvc_gst_split_row(frm))
                    .appendTo($btns);
            }
        }, 150);
    }
}

// --------------------------------------------------------------------------------------
// 7. IN-GRID RECEIPT UPLOADERS & BADGES (WITH HEADER ROW PROTECTION)
// --------------------------------------------------------------------------------------
function render_grid_attach_cell(frm, grid, row_elem, row_data, idx, cfg) {
    const cell = row_elem.find(`.grid-static-col[data-fieldname="${cfg.fieldname}"]`);
    if (!cell.length || !row_data) return;

    const current_val = row_data[cfg.fieldname] || null;
    const is_ext_po_req = cfg.fieldname === 'po_attachment' && row_data.po_type === 'External / Email PO (Not in System)';
    const state_key = `${current_val || 'empty'}|${is_ext_po_req ? 'ext_req' : 'std'}`;
    if (cell.attr('data-rendered-url') === state_key && cell.children().length > 0) return;
    cell.attr('data-rendered-url', state_key);
    cell.empty();

    if (current_val) {
        const badge = $(`
            <div class="ap-attached-badge" style="display:inline-flex; align-items:center; gap:5px; background:${cfg.badgeBg}; border:1px solid ${cfg.badgeBorder}; border-radius:5px; padding:2px 7px; cursor:pointer; max-width:100%;" title="${cfg.viewTitle}">
                <span style="font-size:11px; font-weight:700; color:${cfg.badgeColor}; white-space:nowrap;">${cfg.attachedText}</span>
                <a href="${current_val}" download target="_blank" style="text-decoration:none; color:${cfg.badgeColor}; font-size:11px;" title="Download">⬇️</a>
            </div>
        `);
        badge.on('click', function (e) {
            if ($(e.target).is('a')) return;
            e.stopPropagation();
            open_admin_receipt_gallery(frm, idx);
        });
        cell.append(badge);
    } else {
        const btn_style = is_ext_po_req
            ? 'border:1px dashed #d97706; color:#92400e; font-size:11px; font-weight:700; padding:2px 7px; border-radius:4px; background:#fffbeb; white-space:nowrap;'
            : 'border:1px dashed #94a3b8; color:#475569; font-size:11px; font-weight:600; padding:2px 7px; border-radius:4px; background:#f8fafc; white-space:nowrap;';
        const btn_label = is_ext_po_req ? 'Upload PO Copy *' : cfg.emptyText;
        const upload_btn = $(`
            <button type="button" class="btn btn-xs btn-default ap-upload-btn" style="${btn_style}">
                ${btn_label}
            </button>
        `);
        upload_btn.on('click', function (e) {
            e.stopPropagation();
            const live_row = (grid.grid_rows && grid.grid_rows[idx] && grid.grid_rows[idx].doc) || row_data;
            new frappe.ui.FileUploader({
                folder: 'Home/Attachments',
                doctype: frm.doc.doctype,
                docname: frm.doc.name,
                fieldname: 'vendor_lines',
                on_success: (file_doc) => {
                    frappe.model.set_value(live_row.doctype, live_row.name, cfg.fieldname, file_doc.file_url);
                    calculate_grid_totals(frm);
                    setTimeout(() => bind_custom_grid_uploaders(frm), 200);
                }
            });
        });
        cell.append(upload_btn);
    }
}

function bind_custom_grid_uploaders(frm) {
    if (!frm.fields_dict['vendor_lines'] || !frm.fields_dict['vendor_lines'].grid) return;

    const grid = frm.fields_dict['vendor_lines'].grid;
    const grid_rows = $(grid.wrapper).find('.grid-body .grid-row');

    const attach_configs = [
        {
            fieldname: 'receipt_attachment',
            emptyText: '📷 Add Photo',
            attachedText: '🧾 Attached',
            viewTitle: 'Click to view bill receipt',
            badgeBg: '#ecfdf5',
            badgeBorder: '#10b981',
            badgeColor: '#065f46'
        },
        {
            fieldname: 'bank_proof_attachment',
            emptyText: '🏦 Add Cheque',
            attachedText: '🏦 Cheque',
            viewTitle: 'Click to view bank proof / cheque',
            badgeBg: '#eff6ff',
            badgeBorder: '#3b82f6',
            badgeColor: '#1e40af'
        },
        {
            fieldname: 'po_attachment',
            emptyText: '📑 Add PO',
            attachedText: '📑 Attached',
            viewTitle: 'Click to view PO / approval attachment',
            badgeBg: '#faf5ff',
            badgeBorder: '#a855f7',
            badgeColor: '#6b21a8'
        }
    ];

    grid_rows.each(function (idx) {
        const row_elem = $(this);
        const row_data = (grid.grid_rows && grid.grid_rows[idx] && grid.grid_rows[idx].doc) || (frm.doc.vendor_lines || [])[idx];
        attach_configs.forEach(cfg => render_grid_attach_cell(frm, grid, row_elem, row_data, idx, cfg));
    });
}

function setup_grid_styling(frm) {
    if (!frm.fields_dict['vendor_lines'] || !frm.fields_dict['vendor_lines'].grid) return;
    const grid = frm.fields_dict['vendor_lines'].grid;

    // Refresh custom uploaders and permissions when rows re-render
    grid.wrapper.on('render-complete', function () {
        apply_grid_role_permissions(frm);
        bind_custom_grid_uploaders(frm);
    });
}

// --------------------------------------------------------------------------------------
// 8. 2-COLUMN RECEIPT GALLERY MODAL (WITH DIRECT DOWNLOAD)
// --------------------------------------------------------------------------------------
function open_admin_receipt_gallery(frm, start_idx) {
    const atts = [];
    (frm.doc.vendor_lines || []).forEach((row, idx) => {
        if (row.receipt_attachment) {
            const clean_url = row.receipt_attachment.trim();
            const file_name = clean_url.split('/').pop();
            const ext = (file_name.lastIndexOf('.') !== -1 ? file_name.substring(file_name.lastIndexOf('.')).toLowerCase() : '');
            atts.push({
                source: 'row',
                proof_type: 'bill',
                proof_label: '🧾 1. Vendor Tax Invoice / Bill',
                row_idx: row.idx || (idx + 1),
                vendor: row.vendor_name || row.vendor || 'Vendor Bill',
                vendor_name: row.vendor_name || row.vendor || 'Vendor Bill',
                category: row.vendor_category || 'Admin Expense',
                base_amount: parseFloat(row.base_amount || 0.0),
                gst_amount: parseFloat(row.gst_amount || 0.0),
                tds_amount: parseFloat(row.tds_amount || 0.0),
                amount: parseFloat(row.amount || 0.0),
                company: row.company || '',
                invoice: row.invoice_number || '',
                date: row.invoice_date || frm.doc.posting_date || '',
                file_url: clean_url,
                file_name: file_name,
                is_image: ['.png', '.jpg', '.jpeg', '.webp', '.gif', '.svg'].includes(ext),
                is_pdf: ext === '.pdf',
                extension: ext
            });
        }
        if (row.bank_proof_attachment) {
            const bp_clean = row.bank_proof_attachment.trim();
            const bp_name = bp_clean.split('/').pop();
            const bp_ext = (bp_name.lastIndexOf('.') !== -1 ? bp_name.substring(bp_name.lastIndexOf('.')).toLowerCase() : '');
            atts.push({
                source: 'row',
                proof_type: 'extra',
                proof_label: '🏦 2. Bank Cheque Proof',
                row_idx: row.idx || (idx + 1),
                vendor: row.vendor_name || row.vendor || 'Vendor Bank Proof',
                vendor_name: row.vendor_name || row.vendor || 'Vendor Bank Proof',
                category: 'Bank Account Proof (Cancelled Cheque)',
                base_amount: 0.0,
                gst_amount: 0.0,
                tds_amount: 0.0,
                amount: parseFloat(row.amount || 0.0),
                company: row.company || '',
                invoice: `Cheque / A/C: ${row.bank_account_number || ''}`,
                date: row.invoice_date || frm.doc.posting_date || '',
                file_url: bp_clean,
                file_name: bp_name,
                is_image: ['.png', '.jpg', '.jpeg', '.webp', '.gif', '.svg'].includes(bp_ext),
                is_pdf: bp_ext === '.pdf',
                extension: bp_ext
            });
        }
        if (row.po_attachment) {
            const po_clean = row.po_attachment.trim();
            const po_name = po_clean.split('/').pop();
            const po_ext = (po_name.lastIndexOf('.') !== -1 ? po_name.substring(po_name.lastIndexOf('.')).toLowerCase() : '');
            const is_with_po = row.po_type === 'With PO';
            const is_ext_po = row.po_type === 'External / Email PO (Not in System)';
            const po_title = is_ext_po
                ? (row.external_po_number ? `3. External / Email PO (${row.external_po_number})` : '3. External / Email PO Copy')
                : (is_with_po
                    ? (row.purchase_order ? `📑 3. Purchase Order (${row.purchase_order})` : '📑 3. Purchase Order Copy')
                    : '📑 3. Expense Approval Proof');
            const po_category = is_ext_po
                ? 'External / Email PO Document'
                : (is_with_po ? 'Purchase Order Document' : 'Management Expense Approval');
            const po_ref = is_ext_po && row.external_po_number
                ? `Ext PO: ${row.external_po_number}`
                : (row.purchase_order ? `PO: ${row.purchase_order}` : `Bill: ${row.invoice_number || 'N/A'}`);
            atts.push({
                source: 'row',
                proof_type: 'po',
                proof_label: po_title,
                row_idx: row.idx || (idx + 1),
                vendor: row.vendor_name || row.vendor || 'Vendor Bill',
                vendor_name: row.vendor_name || row.vendor || 'Vendor Bill',
                category: po_category,
                base_amount: 0.0,
                gst_amount: 0.0,
                tds_amount: 0.0,
                amount: parseFloat(row.amount || 0.0),
                company: row.company || '',
                invoice: po_ref,
                date: row.invoice_date || frm.doc.posting_date || '',
                file_url: po_clean,
                file_name: po_name,
                is_image: ['.png', '.jpg', '.jpeg', '.webp', '.gif', '.svg'].includes(po_ext),
                is_pdf: po_ext === '.pdf',
                extension: po_ext
            });
        }
    });

    if (atts.length === 0) {
        frappe.msgprint(__('No bill proofs attached yet. Use 📷 Add Photo to attach receipts.'));
        return;
    }

    if (typeof window.APReceiptGallery !== 'undefined' && typeof window.APReceiptGallery.openModal === 'function') {
        window.APReceiptGallery.openModal(frm, atts, start_idx || 0);
        return;
    }

    // High-Aesthetic 2-Column Fallback Modal
    let cur_idx = start_idx >= 0 && start_idx < atts.length ? start_idx : 0;
    const d = new frappe.ui.Dialog({
        title: `📁 Bill Proof & Receipt Gallery — ${frm.doc.name}`,
        size: 'extra-large',
        fields: [{ fieldtype: 'HTML', fieldname: 'gallery_view' }]
    });

    function render_gallery_content() {
        const item = atts[cur_idx];
        const preview_html = item.is_pdf
            ? `<iframe src="${item.file_url}" style="width:100%; height:550px; border:none; border-radius:8px;"></iframe>`
            : `<div style="text-align:center; padding:10px;"><img src="${item.file_url}" style="max-height:550px; max-width:100%; border-radius:8px; box-shadow:0 4px 12px rgba(0,0,0,0.1);" /></div>`;

        let list_html = '';
        atts.forEach((a, i) => {
            const active = i === cur_idx ? 'background:#eff6ff; border-color:#3b82f6;' : 'background:#ffffff; border-color:#e2e8f0;';
            list_html += `
                <div class="gallery-thumb-item" data-idx="${i}" style="display:flex; align-items:center; gap:10px; padding:8px 12px; border-radius:6px; border:1.5px solid; cursor:pointer; margin-bottom:8px; ${active}">
                    <div style="font-size:18px;">${a.is_pdf ? '📄' : '🖼️'}</div>
                    <div style="flex:1; overflow:hidden;">
                        <div style="font-size:12px; font-weight:700; color:#1e293b; white-space:nowrap; text-overflow:ellipsis; overflow:hidden;">#${a.row_idx}: 🏢 ${a.vendor_name || a.vendor}</div>
                        <div style="font-size:11px; color:#64748b;">₹ ${format_inr(a.amount)} | ${a.company}</div>
                    </div>
                </div>
            `;
        });

        const full_html = `
            <div style="display:flex; gap:16px; height:600px;">
                <div style="width:300px; overflow-y:auto; border-right:1px solid #e2e8f0; padding-right:12px;">
                    <div style="font-size:11px; font-weight:800; color:#64748b; text-transform:uppercase; margin-bottom:8px;">Attached Proofs (${atts.length})</div>
                    ${list_html}
                </div>
                <div style="flex:1; display:flex; flex-direction:column;">
                    <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:10px; padding-bottom:8px; border-bottom:1px solid #f1f5f9;">
                        <div>
                            <div style="font-size:14px; font-weight:800; color:#0f172a;">#${item.row_idx}: 🏢 ${item.vendor_name || item.vendor}</div>
                            <div style="font-size:12px; color:#64748b;">${item.category} | Invoice: <b>${item.invoice || 'N/A'}</b> | Entity: <b>${item.company}</b></div>
                            <div style="font-size:11px; color:#475569; margin-top:2px;">Base: ₹ ${format_inr(item.base_amount)} | GST: ₹ ${format_inr(item.gst_amount)} | TDS: -₹ ${format_inr(item.tds_amount)}</div>
                        </div>
                        <div style="text-align:right; display:flex; align-items:center; gap:8px;">
                            <div style="font-size:16px; font-weight:800; color:#16a34a; margin-right:8px;">Net: ₹ ${format_inr(item.amount)}</div>
                            <a href="${item.file_url}" target="_blank" class="btn btn-xs btn-default" style="font-size:11px;">🔗 View File</a>
                            <a href="${item.file_url}" download target="_blank" class="btn btn-xs btn-primary" style="font-size:11px; background:#2563eb; color:#ffffff;">⬇️ Download</a>
                        </div>
                    </div>
                    <div style="flex:1; overflow:auto; background:#f8fafc; border-radius:8px; border:1px solid #e2e8f0; display:flex; align-items:center; justify-content:center;">
                        ${preview_html}
                    </div>
                </div>
            </div>
        `;

        d.fields_dict.gallery_view.$wrapper.html(full_html);
        d.fields_dict.gallery_view.$wrapper.find('.gallery-thumb-item').on('click', function () {
            cur_idx = parseInt($(this).attr('data-idx'));
            render_gallery_content();
        });
    }

    render_gallery_content();
    d.show();
}

// --------------------------------------------------------------------------------------
// 9. LUXURY DESIGN SYSTEM CSS INJECTION
// --------------------------------------------------------------------------------------

// --------------------------------------------------------------------------------------
// DEFAULT GRID COLUMNS ENFORCEMENT (SHOW ALL 27 COLUMNS IN ROW BY DEFAULT)
// --------------------------------------------------------------------------------------
const REQUIRED_GRID_COLUMNS = [
    { fieldname: 'vendor_category', columns: 2 },
    { fieldname: 'vendor', columns: 2 },
    { fieldname: 'vendor_name', columns: 2 },
    { fieldname: 'invoice_number', columns: 2 },
    { fieldname: 'invoice_date', columns: 2 },
    { fieldname: 'is_gst_split_line', columns: 1 },
    { fieldname: 'company_voucher_no', columns: 2 },
    { fieldname: 'company_voucher_date', columns: 2 },
    { fieldname: 'receipt_attachment', columns: 2 },
    { fieldname: 'po_type', columns: 2 },
    { fieldname: 'purchase_order', columns: 2 },
    { fieldname: 'external_po_number', columns: 2 },
    { fieldname: 'external_po_amount', columns: 2 },
    { fieldname: 'external_po_date', columns: 2 },
    { fieldname: 'po_attachment', columns: 2 },
    { fieldname: 'base_amount', columns: 2 },
    { fieldname: 'tax_type', columns: 2 },
    { fieldname: 'gst_rate', columns: 1 },
    { fieldname: 'cgst_amount', columns: 2 },
    { fieldname: 'sgst_amount', columns: 2 },
    { fieldname: 'igst_amount', columns: 2 },
    { fieldname: 'gst_amount', columns: 2 },
    { fieldname: 'total_invoice_amount', columns: 2 },
    { fieldname: 'tds_section', columns: 3 },
    { fieldname: 'tds_rate', columns: 1 },
    { fieldname: 'tds_amount', columns: 2 },
    { fieldname: 'advance_amount', columns: 2 },
    { fieldname: 'adjustment_amount', columns: 2 },
    { fieldname: 'amount', columns: 2 },
    { fieldname: 'line_status', columns: 2 },
    { fieldname: 'discrepancy_remarks', columns: 3 },
    { fieldname: 'bank_beneficiary_name', columns: 2 },
    { fieldname: 'bank_account_number', columns: 2 },
    { fieldname: 'bank_ifsc_code', columns: 2 },
    { fieldname: 'penny_drop_status', columns: 2 },
    { fieldname: 'bank_proof_attachment', columns: 2 },
    { fieldname: 'remarks', columns: 2 },
    { fieldname: 'is_urgent', columns: 1 },
    { fieldname: 'urgency_reason', columns: 2 }
];

function _is_accounts_voucher_role() {
    return (
        frappe.session.user === 'Administrator' ||
        frappe.user.has_role(['Accounts L1 Auditor', 'Accounts User', 'Accounts Manager', 'Accounts Director', 'AP Director', 'System Manager'])
    );
}

function enforce_default_grid_columns(frm) {
    const child = "Admin Vendor Claim Item";
    const _show_cv = _is_accounts_voucher_role();
    const _active_cols = _show_cv
        ? REQUIRED_GRID_COLUMNS
        : REQUIRED_GRID_COLUMNS.filter(c => c.fieldname !== 'company_voucher_no' && c.fieldname !== 'company_voucher_date');
    const settings = frappe.get_user_settings(frm.doctype, "GridView") || {};

    // 1. Force update user settings if column list differs for current role
    const _cur_names = (settings[child] || []).map(c => c.fieldname).join(',');
    const _req_names = _active_cols.map(c => c.fieldname).join(',');
    if (_cur_names !== _req_names) {
        settings[child] = _active_cols.map(col => ({
            fieldname: col.fieldname,
            columns: col.columns,
            sticky: 0
        }));
        if (!frappe.model.user_settings[frm.doctype]) {
            frappe.model.user_settings[frm.doctype] = {};
        }
        frappe.model.user_settings[frm.doctype]["GridView"] = settings;
        frappe.model.user_settings.save(frm.doctype, "GridView", settings);
    }

    if (!frm.fields_dict['vendor_lines'] || !frm.fields_dict['vendor_lines'].grid) return;
    const grid = frm.fields_dict['vendor_lines'].grid;

    // 2. Ensure required docfields stay visible (except company, service_type, and Accounts-only company_voucher fields for non-Accounts)
    if (grid.docfields) {
        grid.docfields.forEach(df => {
            if (df.fieldname === 'company' || df.fieldname === 'service_type') {
                df.in_list_view = 0;
                df.hidden = 1;
                return;
            }
            if (!_show_cv && (df.fieldname === 'company_voucher_no' || df.fieldname === 'company_voucher_date')) {
                df.in_list_view = 0;
                df.hidden = 1;
                return;
            }
            if (df.fieldname === 'bank_proof_attachment') {
                df.read_only = 0;
            }
            df.in_list_view = 1;
            df.hidden = 0;
        });
    }

    // 3. Rebuild visible columns if mismatched
    if (!grid.visible_columns || grid.visible_columns.length !== _active_cols.length) {
        grid.visible_columns = [];
        grid.user_defined_columns = [];
        grid.setup_visible_columns();
        grid.header_row = null;
        if (grid.wrapper) {
            grid.wrapper.find('.grid-heading-row').empty();
            grid.wrapper.find('.form-grid').css({'left': '0px'});
            grid.wrapper.find('.form-grid-container').scrollLeft(0);
        }
        grid.refresh();
    }

    setTimeout(() => {
        if (grid.wrapper) {
            grid.wrapper.find('.form-grid').css({'left': '0px'});
            grid.wrapper.find('.form-grid-container').scrollLeft(0);
        }
    }, 100);
}

const ADMIN_VENDOR_COL_WIDTHS = {
    vendor_category: 145,
    vendor: 170,
    vendor_name: 170,
    invoice_number: 135,
    invoice_date: 120,
    is_gst_split_line: 115,
    company_voucher_no: 145,
    company_voucher_date: 135,
    receipt_attachment: 140,
    po_type: 195,
    purchase_order: 155,
    external_po_number: 160,
    external_po_amount: 145,
    external_po_date: 125,
    po_attachment: 150,
    base_amount: 125,
    tax_type: 175,
    gst_rate: 90,
    cgst_amount: 115,
    sgst_amount: 115,
    igst_amount: 115,
    gst_amount: 125,
    total_invoice_amount: 135,
    tds_section: 250,
    tds_rate: 95,
    tds_amount: 125,
    amount: 135,
    line_status: 140,
    discrepancy_remarks: 175,
    bank_beneficiary_name: 170,
    bank_account_number: 145,
    bank_ifsc_code: 120,
    penny_drop_status: 130,
    bank_proof_attachment: 145,
    remarks: 175,
    is_urgent: 90,
    urgency_reason: 165
};

function apply_admin_vendor_styles() {
    if (document.getElementById('admin-vendor-flow-styles')) return;

    const col_width_rules = Object.entries(ADMIN_VENDOR_COL_WIDTHS).map(([fn, w]) => `
        [data-fieldname="vendor_lines"] .grid-static-col[data-fieldname="${fn}"] {
            flex: 0 0 ${w}px !important;
            width: ${w}px !important;
            min-width: ${w}px !important;
            max-width: ${w}px !important;
        }
    `).join('');

    const style = document.createElement('style');
    style.id = 'admin-vendor-flow-styles';
    style.innerHTML = `
        .ap-stepper-container { display: flex; align-items: center; gap: 8px; padding: 12px 16px; background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; margin-bottom: 12px; overflow-x: auto; }
        .ap-step-card { display: flex; align-items: center; gap: 8px; padding: 6px 12px; border-radius: 6px; background: #ffffff; border: 1px solid #e2e8f0; flex: 1; transition: all 0.15s ease; min-width: 140px; }
        .ap-step-card.step-completed { background: #f0fdf4; border-color: #86efac; }
        .ap-step-card.step-completed .step-badge { background: #16a34a; color: #ffffff; }
        .ap-step-card.step-completed .step-title { color: #15803d; }
        .ap-step-card.step-active { background: #eff6ff; border-color: #93c5fd; box-shadow: 0 0 0 3px rgba(59, 130, 246, 0.15); }
        .ap-step-card.step-active .step-badge { background: #2563eb; color: #ffffff; }
        .ap-step-card.step-active .step-title { color: #1d4ed8; }
        .ap-step-card.step-error { background: #fef2f2; border-color: #fca5a5; }
        .ap-step-card.step-error .step-badge { background: #dc2626; color: #ffffff; }
        .ap-step-card.step-pending { opacity: 0.65; }
        .step-badge { width: 22px; height: 22px; border-radius: 50%; background: #cbd5e1; color: #475569; display: flex; align-items: center; justify-content: center; font-size: 11px; font-weight: 700; flex-shrink: 0; }
        .step-title { font-size: 12px; font-weight: 700; color: #334155; line-height: 1.2; }
        .step-sub { font-size: 10.5px; color: #64748b; line-height: 1.2; }
        .ap-step-connector { width: 14px; height: 2px; background: #e2e8f0; flex-shrink: 0; }
        .ap-step-connector.line-completed { background: #86efac; }

        .ap-status-banner { display: flex; align-items: center; gap: 14px; padding: 12px 18px; border-radius: 9px; margin-bottom: 14px; box-shadow: 0 1px 3px rgba(0,0,0,0.05); }
        .banner-icon { font-size: 24px; flex-shrink: 0; }
        .banner-content { flex: 1; }
        .banner-title { font-size: 13.5px; font-weight: 700; margin-bottom: 2px; }
        .banner-sub { font-size: 12px; opacity: 0.9; }
        .banner-stat { text-align: right; flex-shrink: 0; }
        .stat-label { font-size: 11px; text-transform: uppercase; letter-spacing: 0.04em; font-weight: 600; opacity: 0.75; }
        .stat-val { font-size: 17px; font-weight: 800; font-family: inherit; }
        .banner-draft { background: #f8fafc; border: 1.5px solid #e2e8f0; color: #334155; }
        .banner-submitted { background: #eff6ff; border: 1.5px solid #bfdbfe; color: #1e40af; }
        .banner-approved { background: #f0fdf4; border: 1.5px solid #bbf7d0; color: #166534; }
        .banner-paid { background: #f0fdf4; border: 1.5px solid #86efac; color: #14532d; }
        .banner-rejected { background: #fef2f2; border: 1.5px solid #fecaca; color: #991b1b; }

        /* Pixel-Locked Horizontal Grid Alignment Across Header & Body Rows */
        [data-fieldname="vendor_lines"] .form-grid-container {
            overflow-x: auto !important;
            position: relative !important;
            width: 100% !important;
            -webkit-overflow-scrolling: touch;
        }
        [data-fieldname="vendor_lines"] .form-grid {
            left: 0px !important;
            position: relative !important;
            width: max-content !important;
            min-width: 100% !important;
            border-radius: 8px;
        }
        [data-fieldname="vendor_lines"] .grid-heading-row,
        [data-fieldname="vendor_lines"] .grid-heading-row .grid-row,
        [data-fieldname="vendor_lines"] .grid-heading-row .data-row,
        [data-fieldname="vendor_lines"] .grid-body .grid-row,
        [data-fieldname="vendor_lines"] .grid-body .grid-row .data-row {
            display: flex !important;
            flex-wrap: nowrap !important;
            align-items: center !important;
            width: max-content !important;
            min-width: max-content !important;
            box-sizing: border-box !important;
        }
        [data-fieldname="vendor_lines"] .grid-body .grid-row,
        [data-fieldname="vendor_lines"] .grid-body .grid-row .data-row {
            min-height: 42px !important;
        }
        /* Lock left checkbox & row-index widths identically on header + rows */
        [data-fieldname="vendor_lines"] .row-check {
            flex: 0 0 36px !important;
            width: 36px !important;
            min-width: 36px !important;
            max-width: 36px !important;
            box-sizing: border-box !important;
            display: flex !important;
            align-items: center !important;
            justify-content: center !important;
            padding: 6px 4px !important;
        }
        [data-fieldname="vendor_lines"] .row-index,
        [data-fieldname="vendor_lines"] .row-index.grid-static-col {
            flex: 0 0 46px !important;
            width: 46px !important;
            min-width: 46px !important;
            max-width: 46px !important;
            box-sizing: border-box !important;
            display: flex !important;
            align-items: center !important;
            justify-content: center !important;
            padding: 6px 4px !important;
        }
        /* Lock right-most settings gear (header) & edit pencil (body) identically */
        [data-fieldname="vendor_lines"] .grid-heading-row .data-row > .col:last-child,
        [data-fieldname="vendor_lines"] .grid-body .data-row > .col:last-child {
            flex: 0 0 42px !important;
            width: 42px !important;
            min-width: 42px !important;
            max-width: 42px !important;
            box-sizing: border-box !important;
            display: flex !important;
            align-items: center !important;
            justify-content: center !important;
            padding: 4px !important;
        }
        /* Common static column formatting */
        [data-fieldname="vendor_lines"] .grid-static-col {
            flex-shrink: 0 !important;
            flex-grow: 0 !important;
            box-sizing: border-box !important;
            overflow: hidden !important;
            text-overflow: ellipsis !important;
            white-space: nowrap !important;
            padding: 6px 8px !important;
            margin: 0 !important;
        }
        [data-fieldname="vendor_lines"] .grid-static-col[data-fieldname="company"] {
            display: none !important;
        }
        /* Keep inputs/selects/textareas inside active row locked to cell width & height */
        [data-fieldname="vendor_lines"] .data-row .field-area,
        [data-fieldname="vendor_lines"] .data-row .static-area,
        [data-fieldname="vendor_lines"] .data-row .form-group {
            width: 100% !important;
            max-width: 100% !important;
            margin: 0 !important;
            overflow: hidden !important;
        }
        [data-fieldname="vendor_lines"] .data-row .form-control,
        [data-fieldname="vendor_lines"] .data-row input,
        [data-fieldname="vendor_lines"] .data-row select,
        [data-fieldname="vendor_lines"] .data-row textarea {
            width: 100% !important;
            max-width: 100% !important;
            min-width: 0 !important;
            height: 28px !important;
            min-height: 28px !important;
            max-height: 28px !important;
            padding: 2px 6px !important;
            font-size: 12px !important;
            box-sizing: border-box !important;
            resize: none !important;
            overflow: hidden !important;
        }
        [data-fieldname="vendor_lines"] .grid-static-col[data-fieldname="external_po_amount"],
        [data-fieldname="vendor_lines"] .grid-static-col[data-fieldname="base_amount"],
        [data-fieldname="vendor_lines"] .grid-static-col[data-fieldname="cgst_amount"],
        [data-fieldname="vendor_lines"] .grid-static-col[data-fieldname="sgst_amount"],
        [data-fieldname="vendor_lines"] .grid-static-col[data-fieldname="igst_amount"],
        [data-fieldname="vendor_lines"] .grid-static-col[data-fieldname="gst_amount"],
        [data-fieldname="vendor_lines"] .grid-static-col[data-fieldname="total_invoice_amount"],
        [data-fieldname="vendor_lines"] .grid-static-col[data-fieldname="tds_amount"] {
            text-align: right;
        }
        [data-fieldname="vendor_lines"] .grid-static-col[data-fieldname="total_invoice_amount"] {
            font-weight: 600;
        }
        [data-fieldname="vendor_lines"] .grid-static-col[data-fieldname="amount"] {
            text-align: right;
            font-weight: 700;
            color: #15803d;
        }
        [data-fieldname="vendor_lines"] .grid-static-col[data-fieldname="gst_rate"],
        [data-fieldname="vendor_lines"] .grid-static-col[data-fieldname="tds_rate"] {
            text-align: center;
        }
        ${col_width_rules}
    `;
    document.head.appendChild(style);
}


function add_awvc_gst_split_row(frm) {
    const rows = frm.doc.vendor_lines || [];
    if (!rows.length) {
        frappe.msgprint(__('Please add the first invoice row before clicking + Split GST Row.'));
        return;
    }
    const prev = rows[rows.length - 1];
    const child = frm.add_child('vendor_lines');
    const copy_fields = [
        'vendor_category', 'service_type', 'vendor', 'vendor_name',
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
    frm.refresh_field('vendor_lines');
    frappe.show_alert({
        message: __('Added GST Split Row for Invoice {0}. Enter the taxable amount & GST rate for this slab.', [prev.invoice_number || '']),
        indicator: 'blue'
    });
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


frappe.ui.form.on('Admin Weekly Vendor Claim', {
    setup: function(frm) {
        frm.set_query('company', function() { return { query: 'ap_automation.services.company_access_service.get_all_ap_companies' }; });
        frm.set_query('company', 'vendor_lines', function() { return { query: 'ap_automation.services.company_access_service.get_all_ap_companies' }; });
    }
});
