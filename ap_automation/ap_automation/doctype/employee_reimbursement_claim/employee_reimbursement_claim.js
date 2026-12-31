
function setup_expense_subtype_query(frm) {
    if (!frm) return;
    try {
        frm.set_df_property('expense_lines', 'hidden', 1, frm.docname, 'expense_type');
        frm.set_df_property('expense_lines', 'reqd', 0, frm.docname, 'expense_type');
        const grid = frm.get_field('expense_lines') && frm.get_field('expense_lines').grid;
        if (grid) {
            grid.set_column_disp('expense_type', false);
        }
    } catch (e) {}
}

/**
 * Show Branch Expense Type at the top of Expense Lines only for Branch Expense & Maintenance.
 */
function toggle_branch_expense_column(frm) {
    if (!frm) return;
    try {
        const is_branch = (frm.doc.claim_category === 'Branch Expense & Maintenance');
        const hidden_val = is_branch ? 0 : 1;
        const list_val = is_branch ? 1 : 0;

        const field = frm.get_field('expense_lines');
        const grid = field && field.grid;
        if (!grid) return;

        frm.set_df_property('expense_lines', 'hidden', hidden_val, frm.docname, 'branch_expense_category');
        frm.set_df_property('expense_lines', 'in_list_view', list_val, frm.docname, 'branch_expense_category');

        const base_meta_df = frappe.meta.get_docfield('Employee Reimbursement Line', 'branch_expense_category');
        if (base_meta_df) {
            base_meta_df.hidden = hidden_val;
            base_meta_df.in_list_view = list_val;
        }
        const meta_df = frappe.meta.get_docfield('Employee Reimbursement Line', 'branch_expense_category', frm.docname);
        if (meta_df) {
            meta_df.hidden = hidden_val;
            meta_df.in_list_view = list_val;
        }
        const grid_df = grid.get_docfield('branch_expense_category');
        if (grid_df) {
            grid_df.hidden = hidden_val;
            grid_df.in_list_view = list_val;
        }
        if (grid.fields_map && grid.fields_map['branch_expense_category']) {
            grid.fields_map['branch_expense_category'].hidden = hidden_val;
            grid.fields_map['branch_expense_category'].in_list_view = list_val;
        }
        if (Array.isArray(grid.docfields)) {
            const found_df = grid.docfields.find(d => d.fieldname === 'branch_expense_category');
            if (found_df) {
                found_df.hidden = hidden_val;
                found_df.in_list_view = list_val;
            }
        }

        if (Array.isArray(grid.grid_rows) && grid.grid_rows.length > 0) {
            grid.update_docfield_property('branch_expense_category', 'hidden', hidden_val);
            grid.update_docfield_property('branch_expense_category', 'in_list_view', list_val);
        }

        // Preserve Branch Expense Type column when user saved older custom GridView columns
        if (is_branch) {
            const us = frappe.get_user_settings(frm.doctype, 'GridView');
            const custom_cols = us && us['Employee Reimbursement Line'];
            if (Array.isArray(custom_cols) && custom_cols.length > 0 && !custom_cols.some(c => c.fieldname === 'branch_expense_category')) {
                custom_cols.splice(1, 0, { fieldname: 'branch_expense_category', columns: 2 });
            }
        }

        if (grid._branch_col_visible !== is_branch) {
            grid._branch_col_visible = is_branch;
            grid.reset_grid();
            setTimeout(() => bind_custom_grid_uploaders(frm), 150);
        }
    } catch (e) {}
}

function is_company_line_category(frm) {
    const cat = frm && frm.doc && frm.doc.claim_category;
    return cat === 'General Expense' || cat === 'Branch Expense & Maintenance';
}

function toggle_line_company_column(frm) {
    if (!frm) return;
    try {
        const show_company = is_company_line_category(frm);
        const hidden_val = show_company ? 0 : 1;
        const list_val = show_company ? 1 : 0;

        const field = frm.get_field('expense_lines');
        const grid = field && field.grid;
        if (!grid) return;

        frm.set_df_property('expense_lines', 'hidden', hidden_val, frm.docname, 'company');
        frm.set_df_property('expense_lines', 'in_list_view', list_val, frm.docname, 'company');

        const base_meta_df = frappe.meta.get_docfield('Employee Reimbursement Line', 'company');
        if (base_meta_df) {
            base_meta_df.hidden = hidden_val;
            base_meta_df.in_list_view = list_val;
        }
        const meta_df = frappe.meta.get_docfield('Employee Reimbursement Line', 'company', frm.docname);
        if (meta_df) {
            meta_df.hidden = hidden_val;
            meta_df.in_list_view = list_val;
        }
        const grid_df = grid.get_docfield('company');
        if (grid_df) {
            grid_df.hidden = hidden_val;
            grid_df.in_list_view = list_val;
        }
        if (grid.fields_map && grid.fields_map['company']) {
            grid.fields_map['company'].hidden = hidden_val;
            grid.fields_map['company'].in_list_view = list_val;
        }
        if (Array.isArray(grid.docfields)) {
            const found_df = grid.docfields.find(d => d.fieldname === 'company');
            if (found_df) {
                found_df.hidden = hidden_val;
                found_df.in_list_view = list_val;
            }
        }
        if (Array.isArray(grid.grid_rows) && grid.grid_rows.length > 0) {
            grid.update_docfield_property('company', 'hidden', hidden_val);
            grid.update_docfield_property('company', 'in_list_view', list_val);
        }

        if (show_company) {
            const us = frappe.get_user_settings(frm.doctype, 'GridView');
            const custom_cols = us && us['Employee Reimbursement Line'];
            if (Array.isArray(custom_cols) && custom_cols.length > 0 && !custom_cols.some(c => c.fieldname === 'company')) {
                custom_cols.splice(1, 0, { fieldname: 'company', columns: 2 });
            }
        }
        if (grid._company_col_visible !== show_company) {
            grid._company_col_visible = show_company;
            grid.reset_grid();
            setTimeout(() => bind_custom_grid_uploaders(frm), 150);
        }
    } catch (e) {}
}

function render_company_wise_summary(frm) {
    if (!frm) return;
    const show = is_company_line_category(frm);
    frm.toggle_display('sb_company_wise_summary', show);
    frm.toggle_display('company_wise_summary_html', show);
    const fld = frm.get_field('company_wise_summary_html');
    if (!fld || !fld.$wrapper) return;
    if (!show) {
        fld.$wrapper.html('');
        return;
    }

    const lines = frm.doc.expense_lines || [];
    const per_diem_amt = (cint(frm.doc.is_per_diem_claimed) === 1 || parseFloat(frm.doc.per_diem_amount || 0.0) > 0)
        ? parseFloat(frm.doc.per_diem_amount || 0.0)
        : 0.0;

    if (lines.length === 0 && per_diem_amt <= 0) {
        fld.$wrapper.html('<div style="padding: 10px 12px; background: #f8fafc; border: 1px dashed #cbd5e1; border-radius: 6px; color: #64748b; font-size: 12px;">Add expense lines with a Company to view the Company-Wise Spend Breakdown.</div>');
        return;
    }

    const by_company = {};
    let overall_count = 0;
    let overall_bills = 0.0;
    let overall_per_diem = 0.0;
    let overall_payable = 0.0;

    lines.forEach(row => {
        const comp = (row.company || frm.doc.company || 'Unassigned Company').trim();
        const amt = parseFloat(row.amount || 0.0);
        const disputed = cint(row.is_disputed) === 1;
        if (!by_company[comp]) {
            by_company[comp] = { count: 0, bills: 0.0, per_diem: 0.0, payable: 0.0 };
        }
        by_company[comp].count += 1;
        by_company[comp].bills += amt;
        if (!disputed) {
            by_company[comp].payable += amt;
        }
        overall_count += 1;
        overall_bills += amt;
        if (!disputed) {
            overall_payable += amt;
        }
    });

    if (per_diem_amt > 0) {
        const pd_comp = (frm.doc.company || 'Unassigned Company').trim();
        if (!by_company[pd_comp]) {
            by_company[pd_comp] = { count: 0, bills: 0.0, per_diem: 0.0, payable: 0.0 };
        }
        by_company[pd_comp].per_diem += per_diem_amt;
        by_company[pd_comp].payable += per_diem_amt;
        overall_per_diem += per_diem_amt;
        overall_payable += per_diem_amt;
    }

    const fmt = (val) => '₹ ' + (Math.round(val * 100) / 100).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    const rows_html = Object.keys(by_company).map(comp => {
        const d = by_company[comp];
        return '<tr>' +
            '<td style="padding: 8px 12px; border-bottom: 1px solid #e2e8f0; font-weight: 500; color: #1e293b;">' + frappe.utils.escape_html(comp) + '</td>' +
            '<td style="padding: 8px 12px; border-bottom: 1px solid #e2e8f0; text-align: center; color: #475569;">' + d.count + '</td>' +
            '<td style="padding: 8px 12px; border-bottom: 1px solid #e2e8f0; text-align: right; color: #1e293b;">' + fmt(d.bills) + '</td>' +
            '<td style="padding: 8px 12px; border-bottom: 1px solid #e2e8f0; text-align: right; color: #0369a1;">' + fmt(d.per_diem) + '</td>' +
            '<td style="padding: 8px 12px; border-bottom: 1px solid #e2e8f0; text-align: right; font-weight: 600; color: #0f172a;">' + fmt(d.payable) + '</td>' +
        '</tr>';
    }).join('');

    const html = '<div style="margin-top: 6px; border: 1px solid #cbd5e1; border-radius: 8px; overflow: hidden; background: #fff;">' +
        '<div style="padding: 8px 12px; background: #f1f5f9; border-bottom: 1px solid #cbd5e1; font-weight: 600; font-size: 12px; color: #1e3a8a; text-transform: uppercase; letter-spacing: 0.3px;">Company-Wise Spend Breakdown</div>' +
        '<table style="width: 100%; border-collapse: collapse; font-size: 12.5px;">' +
            '<thead>' +
                '<tr style="background: #f8fafc; color: #475569; font-size: 11.5px; text-transform: uppercase;">' +
                    '<th style="padding: 8px 12px; text-align: left; border-bottom: 1px solid #e2e8f0;">Company</th>' +
                    '<th style="padding: 8px 12px; text-align: center; border-bottom: 1px solid #e2e8f0;">Bills</th>' +
                    '<th style="padding: 8px 12px; text-align: right; border-bottom: 1px solid #e2e8f0;">Bills Total (₹)</th>' +
                    '<th style="padding: 8px 12px; text-align: right; border-bottom: 1px solid #e2e8f0;">Food Per Diem (₹)</th>' +
                    '<th style="padding: 8px 12px; text-align: right; border-bottom: 1px solid #e2e8f0;">Net Payable (₹)</th>' +
                '</tr>' +
            '</thead>' +
            '<tbody>' + rows_html + '</tbody>' +
            '<tfoot>' +
                '<tr style="background: #eff6ff; font-weight: 700; color: #1e3a8a;">' +
                    '<td style="padding: 9px 12px; border-top: 2px solid #bfdbfe;">Overall Total</td>' +
                    '<td style="padding: 9px 12px; border-top: 2px solid #bfdbfe; text-align: center;">' + overall_count + '</td>' +
                    '<td style="padding: 9px 12px; border-top: 2px solid #bfdbfe; text-align: right;">' + fmt(overall_bills) + '</td>' +
                    '<td style="padding: 9px 12px; border-top: 2px solid #bfdbfe; text-align: right;">' + fmt(overall_per_diem) + '</td>' +
                    '<td style="padding: 9px 12px; border-top: 2px solid #bfdbfe; text-align: right;">' + fmt(overall_payable) + '</td>' +
                '</tr>' +
            '</tfoot>' +
        '</table>' +
    '</div>';
    fld.$wrapper.html(html);
}

// Copyright (c) 2026, Quantique and contributors
// For license information, please see license.txt

frappe.ui.form.on('Employee Reimbursement Claim', {
    before_save: function(frm) {
        if (frm.doc.claim_category === 'Client Visit Travel') {
            if (frm.doc.expense_lines && frm.doc.expense_lines.length > 0) {
                const valid_lines = (frm.doc.expense_lines || []).filter(r => (parseFloat(r.amount || 0) > 0 || r.receipt_attachment));
                if (valid_lines.length !== frm.doc.expense_lines.length) {
                    frm.doc.expense_lines = valid_lines;
                    frm.refresh_field('expense_lines');
                }
            }
        } else {
            if (frm.doc.expense_lines && frm.doc.expense_lines.length > 0) {
                const valid_lines = (frm.doc.expense_lines || []).filter(r => (
                    parseFloat(r.amount || 0) > 0 || r.receipt_attachment || r.merchant_name || r.invoice_number || (r.description && r.description.trim())
                ));
                if (valid_lines.length !== frm.doc.expense_lines.length) {
                    frm.doc.expense_lines = valid_lines;
                    frm.refresh_field('expense_lines');
                }
            }
        }

        if (frm.doc.client_visit_legs && frm.doc.client_visit_legs.length > 0) {
            const valid_legs = (frm.doc.client_visit_legs || []).filter(r => (
                r.client_name || r.from_location || r.to_location || parseFloat(r.distance_km || 0) > 0 || parseFloat(r.leg_amount || 0) > 0
            ));
            if (valid_legs.length !== frm.doc.client_visit_legs.length) {
                frm.doc.client_visit_legs = valid_legs;
                frm.refresh_field('client_visit_legs');
            }
        }
    },
    setup: function(frm) {
        apply_claim_flow_styles();
        setup_expense_subtype_query(frm);
        toggle_branch_expense_column(frm);
        toggle_line_company_column(frm);
        render_company_wise_summary(frm);
        frm.set_query('pre_travel_request', function() {
            return {
                filters: {
                    employee: frm.doc.employee || '',
                    status: 'Approved'
                }
            };
        });
        frm.set_query('expense_type', 'expense_lines', function(doc, cdt, cdn) {
            let cat = doc.claim_category || 'General Expense';
            if (cat === 'Team Bonding') cat = 'Team Lunch / Outing';
            if (cat === 'Branch Expense') cat = 'Branch Expense & Maintenance';
            return {
                filters: {
                    parent_claim_category: cat,
                    is_active: 1
                }
            };
        });
        frm.set_query('employee_id', 'participants', function() {
            return {
                query: 'ap_automation.services.team_bonding_wallet_service.get_team_participants_query',
                filters: {
                    company: frm.doc.company || ''
                }
            };
        });
    },

    onload_post_render: function(frm) {
        disable_auto_save_on_attach(frm); setTimeout(() => bind_custom_grid_uploaders(frm), 300);
    },

    onload: function(frm) {
        frappe.require('/assets/ap_automation/css/ap_automation.css');
        if (frm.is_new() && !frm.doc.employee) {
            frappe.call({
                method: "ap_automation.ap_automation.doctype.employee_reimbursement_claim.employee_reimbursement_claim.get_employee_claim_profile",
                args: { user_id: frappe.session.user },
                callback: function(r) {
                    if (r && r.message) {
                        let m = r.message;
                        if (m.name) frm.set_value('employee', m.name);
                        if (m.employee_name) frm.set_value('employee_name', m.employee_name);
                        if (m.company) frm.set_value('company', m.company);
                        if (m.department) frm.set_value('department', m.department);
                        if (m.bank_name) frm.set_value('bank_name', m.bank_name);
                        if (m.bank_account_number) frm.set_value('bank_account_number', m.bank_account_number);
                        if (m.bank_ifsc_code) frm.set_value('bank_ifsc_code', m.bank_ifsc_code);
                        if (m.reports_to) frm.set_value('reporting_manager', m.reports_to);
                    }
                }
            });
        }
    },

    refresh: function(frm) {
        if (!document.getElementById('ap-expense-grid-full-headers-css')) {
            const style = document.createElement('style');
            style.id = 'ap-expense-grid-full-headers-css';
            style.innerHTML = `
                [data-fieldname="expense_lines"] .form-grid {
                    overflow-x: auto !important;
                }
                [data-fieldname="expense_lines"] .grid-heading-row,
                [data-fieldname="expense_lines"] .grid-row > .data-row {
                    min-width: max-content !important;
                }
                [data-fieldname="expense_lines"] .grid-heading-row .col:not(.row-check):not(.row-index):not(:last-child),
                [data-fieldname="expense_lines"] .grid-row > .data-row .col:not(.row-check):not(.row-index):not(:last-child) {
                    min-width: 145px !important;
                    flex: 1 0 145px !important;
                }
                [data-fieldname="expense_lines"] .grid-heading-row .col .static-area,
                [data-fieldname="expense_lines"] .grid-heading-row .col {
                    white-space: normal !important;
                    overflow: visible !important;
                    text-overflow: clip !important;
                    line-height: 1.25 !important;
                }
            `;
            document.head.appendChild(style);
        }
        if (frm.doc.docstatus === 0) {
            frm.enable_save();
            if (frm.page.btn_primary) {
                frm.page.btn_primary.show().removeClass('hide');
            }
        }
        $(frm.wrapper).off('dirty.ap_erc_save_guard').on('dirty.ap_erc_save_guard', function() {
            if (frm.doc.docstatus === 0 && frm.page && frm.page.btn_primary) {
                frm.enable_save();
                frm.page.set_primary_action(__('Save'), () => frm.save());
                frm.page.btn_primary.show().removeClass('hide');
            }
        });
        if (!frm.doc.claim_category) {
            frm.doc.claim_category = 'General Expense';
        }
        if (frm.doc.claim_category === 'Dinner Allowance' && (!frm.doc.dinner_allowance_amount || parseFloat(frm.doc.dinner_allowance_amount) <= 0)) {
            frm.set_value('dinner_allowance_amount', 200.0);
        }

        frm.trigger('setup_form_immutability');
        render_unified_claim_header(frm);

        // Strict JV Number & JV Date Permissions: Only Accounts L1 Auditor, Accounts Director, System Manager
        const is_accounts_jv = frappe.user.has_role(['Accounts L1 Auditor', 'Accounts Director', 'System Manager']) || frappe.session.user === 'Administrator';
        if (is_accounts_jv) {
            frm.set_df_property('jv_number', 'read_only', 0);
            frm.set_df_property('jv_date', 'read_only', 0);
        } else {
            frm.set_df_property('jv_number', 'read_only', 1);
            frm.set_df_property('jv_date', 'read_only', 1);
        }

        toggle_category_sections(frm, false);
        toggle_per_diem_fields(frm);
        if (!cint(frm.doc.is_per_diem_claimed)) {
            if (parseFloat(frm.doc.per_diem_amount || 0) !== 0) {
                frm.doc.per_diem_amount = 0;
                frm.refresh_field('per_diem_amount');
            }
        }
        setup_expense_subtype_query(frm);
        toggle_branch_expense_column(frm);
        toggle_line_company_column(frm);
        render_company_wise_summary(frm);
        frm.trigger('setup_dashboard_alerts');
        frm.trigger('render_stage_action_buttons');
        frm.trigger('setup_receipt_gallery_and_tools');
        setup_team_participants_query(frm);
        frm.set_query('employee_id', 'participants', function() {
            return {
                query: 'ap_automation.services.team_bonding_wallet_service.get_team_participants_query',
                filters: {
                    company: frm.doc.company || ''
                }
            };
        });
        if (frm.doc.pre_travel_request || frm.doc.pre_approval_attachment) {
            frm.add_custom_button(__('📋 View Pre-Approval'), function() {
                show_pre_travel_approval_dialog(frm);
            });
        }
        if (frm.doc.is_per_diem_claimed) {
            frm.add_custom_button(__('📅 Generate Meal Schedule'), function() {
                generate_per_diem_breakdown_dialog(frm);
            }, __('Per Diem'));
        }
        if (!frm.is_new() && !['Paid', 'Cancelled', 'Settled'].includes(frm.doc.status || '') && _ap_can_change_entity()) {
            frm.add_custom_button(__('Change Entity / Company'), () => _ap_open_change_entity_dialog(frm), __('Actions'));
        }
                frm.trigger('calculate_totals');
        disable_auto_save_on_attach(frm); setTimeout(() => bind_custom_grid_uploaders(frm), 250);
    },

    setup_form_immutability: function(frm) {
        const is_returned_to_emp = [
            'Returned to Employee', 'Disputed', 'Pending Employee Resubmission', 'Returned for Correction', 'Returned', 'Rejected'
        ].includes(frm.doc.status) || (frm.doc.status && frm.doc.status.startsWith('Returned'));
        const is_draft_or_returned = frm.is_new() || !frm.doc.status || frm.doc.status === 'Draft' || is_returned_to_emp;

        // Dynamic Role & Permission Check: respects Role Permission Manager Write checkbox
        const has_write_perm = frm.has_perm('write') || (frappe.model && frappe.model.can_write && frappe.model.can_write(frm.doctype));
        const is_reviewer_role = frappe.user.has_role([
            'Receptionist',
            'Admin L1 Approver',
            'Admin L2 Approver',
            'Admin Manager',
            'Accounts L1 Auditor',
            'Accounts User',
            'Accounts Manager',
            'Accounts Director',
            'System Manager'
        ]) || frappe.session.user === 'Administrator';

        const can_edit_lines = is_draft_or_returned || (has_write_perm && is_reviewer_role);
        const is_receptionist_proxy = (frappe.user.has_role(['Receptionist', 'System Manager']) || frappe.session.user === 'Administrator') && frm.doc.claim_category === 'Dinner Allowance';

        frm.set_df_property('claim_category', 'read_only', !is_draft_or_returned);
        if (is_receptionist_proxy && is_draft_or_returned) {
            frm.set_df_property('employee', 'read_only', 0);
            frm.set_df_property('is_proxy_claim', 'read_only', 0);
            frm.set_df_property('employee', 'description', __('Receptionist Proxy: Select Office Assistant or staff member to file dinner allowance on their behalf.'));
        } else {
            frm.set_df_property('employee', 'read_only', !is_draft_or_returned);
            frm.set_df_property('is_proxy_claim', 'read_only', 1);
            frm.set_df_property('employee', 'description', '');
        }
        frm.set_df_property('pre_travel_request', 'read_only', !is_draft_or_returned);
        frm.set_df_property('pre_approval_attachment', 'read_only', !is_draft_or_returned);
        frm.set_df_property('expense_lines', 'read_only', !can_edit_lines);
        frm.set_df_property('client_visit_legs', 'read_only', !can_edit_lines);
        frm.set_df_property('participants', 'read_only', !can_edit_lines);
        frm.set_df_property('per_diem_breakdown', 'read_only', !is_draft_or_returned);
        frm.set_df_property('status', 'read_only', 1);
        if (frm.fields_dict.expense_lines && frm.fields_dict.expense_lines.grid) {
            try {
                frm.fields_dict.expense_lines.grid.update_docfield_property('dispute_reason', 'read_only', is_reviewer_role ? 0 : 1);
            } catch (e) {}
        }
    },

    employee: function(frm) {
        if (frm.doc.employee) {
            frappe.call({
                method: "ap_automation.ap_automation.doctype.employee_reimbursement_claim.employee_reimbursement_claim.get_employee_claim_profile",
                args: { employee: frm.doc.employee },
                callback: function(r) {
                    if (r && r.message) {
                        let m = r.message;
                        frm.set_value('employee_name', m.employee_name || '');
                        frm.set_value('company', m.company || '');
                        frm.set_value('department', m.department || '');
                        frm.set_value('bank_name', m.bank_name || '');
                        frm.set_value('bank_account_number', m.bank_account_number || '');
                        frm.set_value('bank_ifsc_code', m.bank_ifsc_code || '');
                        if (m.reports_to) {
                            frm.set_value('reporting_manager', m.reports_to);
                        }
                    }
                }
            });
        } else {
            frm.set_value('employee_name', '');
            frm.set_value('department', '');
            frm.set_value('company', '');
            frm.set_value('bank_name', '');
            frm.set_value('bank_account_number', '');
            frm.set_value('bank_ifsc_code', '');
        }
    },

    claim_category: function(frm) {
        render_unified_claim_header(frm);
        // Strict JV Number & JV Date Permissions: Only Accounts L1 Auditor, Accounts Director, System Manager
        const is_accounts_jv = frappe.user.has_role(['Accounts L1 Auditor', 'Accounts Director', 'System Manager']) || frappe.session.user === 'Administrator';
        if (is_accounts_jv) {
            frm.set_df_property('jv_number', 'read_only', 0);
            frm.set_df_property('jv_date', 'read_only', 0);
        } else {
            frm.set_df_property('jv_number', 'read_only', 1);
            frm.set_df_property('jv_date', 'read_only', 1);
        }

        if (frm.doc.claim_category === 'Dinner Allowance') {
            if (!frm.doc.dinner_allowance_amount || parseFloat(frm.doc.dinner_allowance_amount) <= 0) {
                frm.set_value('dinner_allowance_amount', 200.0);
            }
        }
        toggle_category_sections(frm, true);
        setup_expense_subtype_query(frm);
        toggle_branch_expense_column(frm);
        toggle_line_company_column(frm);
        render_company_wise_summary(frm);
        update_multi_leg_travel_calculations(frm);
        update_team_lunch_calculations(frm);
        frm.trigger('calculate_totals');
        frm.refresh_field('expense_lines');
        disable_auto_save_on_attach(frm); setTimeout(() => bind_custom_grid_uploaders(frm), 250);
    },

    activity_date: function(frm) {
        if (frm.doc.claim_category === 'Team Lunch / Outing') {
            refresh_all_participant_wallets(frm);
            frm.trigger('setup_dashboard_alerts');
        }
    },

    expense_type: function(frm) {
        frm.trigger('claim_category');
    },

    dinner_allowance_amount: function(frm) {
        frm.trigger('calculate_totals');
    },

    swipe_out_time: function(frm) {
        frm.trigger('calculate_totals');
    },

    pre_travel_request: function(frm) {
        if (!frm.doc.pre_travel_request) return;
        frappe.call({
            method: "ap_automation.ap_automation.doctype.employee_reimbursement_claim.employee_reimbursement_claim.get_pre_travel_details",
            args: { pre_travel_name: frm.doc.pre_travel_request },
            callback: function(r) {
                if (r && r.message && r.message.name) {
                    let ptr = r.message;
                    if (!frm.doc.purpose_of_visit && ptr.trip_purpose) {
                        frm.set_value('purpose_of_visit', ptr.trip_purpose);
                    }
                    if (ptr.disbursed_advance_amount && (!frm.doc.advance_amount || parseFloat(frm.doc.advance_amount) <= 0)) {
                        frm.set_value('advance_amount', ptr.disbursed_advance_amount);
                    }

                    // Auto-populate planned client visits into client_visit_legs
                    let visits = ptr.planned_client_visits || [];
                    if (visits.length > 0) {
                        let legs = frm.doc.client_visit_legs || [];
                        let has_meaningful_legs = legs.some(l => l.client_name || l.from_location || l.to_location || (l.distance_km && l.distance_km > 0));
                        if (!has_meaningful_legs) {
                            frm.clear_table('client_visit_legs');
                            visits.forEach(function(v) {
                                let row = frm.add_child('client_visit_legs');
                                row.visit_date = v.visit_date || ptr.departure_date || frappe.datetime.nowdate();
                                row.client_name = v.client_name || '';
                                row.client_code = v.client_code || '';
                                row.client_phone = v.client_phone || '';
                                row.from_location = v.from_location || '';
                                row.to_location = v.to_location || '';
                                row.purpose = v.purpose || ptr.trip_purpose || '';
                                row.mode_of_travel = 'Auto / Taxi (Bill / Meter)';
                            });
                            frm.refresh_field('client_visit_legs');
                            frappe.show_alert({
                                message: __('✅ Auto-populated ' + visits.length + ' client visit leg(s) from Pre-Travel Request.'),
                                indicator: 'green'
                            });
                        }
                    }

                    // Auto-populate per diem dates if dates are present
                    if (ptr.departure_date && ptr.return_date && frm.doc.is_per_diem_claimed) {
                        generate_per_diem_breakdown_from_dates(frm, ptr.departure_date, ptr.return_date);
                    }
                }
            }
        });
    },

    is_per_diem_claimed: function(frm) {
        toggle_per_diem_fields(frm);
        if (cint(frm.doc.is_per_diem_claimed)) {
            let days = parseInt(frm.doc.per_diem_days || 0, 10);
            if (!days || days < 1) {
                days = 1;
                frm.set_value('per_diem_days', 1);
            }
            if (!cint(frm.doc.claim_breakfast) && !cint(frm.doc.claim_lunch) && !cint(frm.doc.claim_dinner)) {
                frm.set_value('claim_breakfast', 1);
                frm.set_value('claim_lunch', 1);
                frm.set_value('claim_dinner', 1);
            }
            if (days > 1) {
                sync_per_diem_breakdown_rows(frm, days);
            }
        } else {
            frm.set_value('per_diem_days', 0);
            frm.set_value('claim_breakfast', 0);
            frm.set_value('claim_lunch', 0);
            frm.set_value('claim_dinner', 0);
            frm.set_value('per_diem_amount', 0);
            frm.clear_table('per_diem_breakdown');
            frm.refresh_field('per_diem_breakdown');
        }
        update_multi_leg_travel_calculations(frm);
    },

    per_diem_days: function(frm) {
        if (!cint(frm.doc.is_per_diem_claimed)) {
            update_multi_leg_travel_calculations(frm);
            return;
        }
        let days = parseInt(frm.doc.per_diem_days || 0, 10);
        if (isNaN(days) || days < 1) {
            days = 1;
            frm.doc.per_diem_days = 1;
            frm.refresh_field('per_diem_days');
        }
        sync_per_diem_breakdown_rows(frm, days);
        update_multi_leg_travel_calculations(frm);
    },

    claim_breakfast: function(frm) {
        update_multi_leg_travel_calculations(frm);
    },

    claim_lunch: function(frm) {
        update_multi_leg_travel_calculations(frm);
    },

    claim_dinner: function(frm) {
        update_multi_leg_travel_calculations(frm);
    },

    per_diem_amount: function(frm) {
        update_multi_leg_travel_calculations(frm);
    },

    setup_dashboard_alerts: function(frm) {
        if (frm && frm.dashboard && typeof frm.dashboard.clear_headline === 'function') {
            frm.dashboard.clear_headline();
        }
        const is_returned_to_emp = [
            'Returned to Employee', 'Disputed', 'Pending Employee Resubmission', 'Returned for Correction', 'Returned', 'Rejected'
        ].includes(frm.doc.status) || (frm.doc.status && frm.doc.status.startsWith('Returned'));
        if (is_returned_to_emp) {
            frm.dashboard.set_headline_alert(
                __('<div class="alert alert-danger" style="margin-bottom: 0;">' +
                   '<strong>⚠️ Claim Returned for Correction / Clarification</strong><br>' +
                   '<strong>Returned By:</strong> {0} | <strong>Reason:</strong> {1}<br>' +
                   '<em>Note: Resubmitting without cost increase will <strong>Fast-Track</strong> directly back to the reviewer!</em>' +
                   '</div>',
                   [frm.doc.rejected_by_role || 'Reviewer', frm.doc.rejection_reason || 'See audit comments']
                )
            );
        } else if (frm.doc.is_resubmission) {
            frm.dashboard.set_headline_alert(
                __('<div class="alert alert-info" style="margin-bottom: 0;">' +
                   '<strong>⚡ Fast-Track Resubmission Active</strong><br>' +
                   'Baseline Amount: INR {0} | Previous Hash: {1}' +
                   '</div>',
                   [frm.doc.baseline_amount_at_rejection || 0.0, frm.doc.baseline_lines_hash || 'N/A']
                )
            );
                } else if (['Queued in Admin Batch', 'Queued for Friday Admin Review', 'Pending Admin Batch', 'Receptionist Verified', 'Admin L2 Approved', 'Pending Accounts L1', 'Pending Accounts L1 Audit'].includes(frm.doc.status)) {
            const is_admin_phase = ['Queued in Admin Batch', 'Queued for Friday Admin Review', 'Pending Admin Batch', 'Receptionist Verified'].includes(frm.doc.status);
            const verified_str = frm.doc.receptionist_verified_on ? frappe.datetime.str_to_user(frm.doc.receptionist_verified_on) : 'Verified by Receptionist';
            const batch_label = frm.doc.weekly_audit_batch
                ? `<a href="/desk/weekly-accounts-audit-batch/${encodeURIComponent(frm.doc.weekly_audit_batch)}" target="_blank" style="text-decoration: underline; font-weight: 700; color: #166534;">${frm.doc.weekly_audit_batch}</a>`
                : `<span class="badge" style="background: #dcfce7; color: #15803d; font-weight: 600; padding: 4px 8px; border-radius: 4px;">Accumulating for Next Batch Cut-Off</span>`;

            frm.dashboard.set_headline_alert(
                `<div class="alert alert-info" style="margin-bottom: 0; background: #f0fdf4; border: 1px solid #86efac; color: #166534; border-radius: 8px; padding: 12px 16px;">
                    <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px;">
                        <div>
                            <strong style="font-size: 13px;">📦 ${is_admin_phase ? 'Queued for Weekly Admin Settlement Batch' : 'Queued for Weekly Accounts Disbursal Audit'}</strong><br>
                            <span style="font-size: 11px; color: #15803d;">
                                Receipts Verified on: <strong>${verified_str}</strong> | Expected Settlement Run: <strong>Friday 10:00 AM / 12:00 PM</strong> (or Mid-Week On-Demand Sync)
                            </span>
                        </div>
                        <div style="font-size: 12px; background: #ffffff; padding: 4px 10px; border-radius: 6px; border: 1px solid #bbf7d0;">
                            Assigned Batch: ${batch_label}
                        </div>
                    </div>
                </div>`
            );
} else if (frm.doc.claim_category === 'Team Lunch / Outing' && frm.doc.activity_date) {
            const act = frappe.datetime.str_to_obj(frm.doc.activity_date);
            const post = frappe.datetime.str_to_obj(frm.doc.posting_date || frappe.datetime.get_today());
            const diff_days = Math.floor((post - act) / (1000 * 60 * 60 * 24));
            if (diff_days > 7) {
                frm.dashboard.set_headline_alert(
                    __('<div class="alert alert-warning" style="margin-bottom: 0; background-color: #fff3cd; color: #856404; border: 1px solid #ffeeba; border-radius: 6px; padding: 10px 14px;">' +
                       '<strong>⚠️ 7-Day Policy Notice (ACM-QTB-1.0)</strong><br>' +
                       'This claim is raised <strong>{0} days</strong> after the team activity event (Standard window is within 7 days).<br>' +
                       '<em>ℹ️ Submission is allowed. Admin / Approver can review and either approve as an exception or reject with remarks.</em>' +
                       '</div>',
                       [diff_days]
                    )
                );
            }
        }
    },

    render_stage_action_buttons: function(frm) {
        if (frm.is_new()) return;

        const status = frm.doc.status || 'Draft';
        const current_user = frappe.session.user;
        const user_roles = frappe.user_roles || [];
        const is_owner = (frm.doc.owner === current_user);
        const is_system_mgr = user_roles.includes('System Manager') || user_roles.includes('Administrator') || current_user === 'Administrator';
        const is_manager = (frm.doc.manager_user_id === current_user) || is_system_mgr;

        // 1. Submit for Verification (Owner / Claimant in Draft)
        if (['Draft'].includes(status) && (is_owner || is_system_mgr)) {
            frm.add_custom_button(__('🚀 Submit for Verification'), function() {
                // Exhaustive Client-Side Pre-Validation for All Categories
                if (!frm.doc.employee) {
                    frappe.msgprint({
                        title: __('Missing Employee'),
                        message: __('⚠️ Please select an <b>Employee ID</b> before submitting.'),
                        indicator: 'red'
                    });
                    frm.scroll_to_field('employee');
                    return;
                }

                if (!frm.doc.reporting_manager) {
                    frappe.msgprint({
                        title: __('Missing Reporting Manager in HRMS'),
                        message: __('⚠️ <b>HRMS Hierarchy Error</b>:<br>No Reporting Manager is mapped for Employee <b>' + frm.doc.employee + '</b> (' + (frm.doc.employee_name || '') + ').<br><br>Please contact HR to assign the <b>Reports To</b> manager in Employee Master before submitting this claim.'),
                        indicator: 'red'
                    });
                    return;
                }

                const remarksVal = String(frm.doc.claim_remarks || '').trim();
                if (remarksVal.length < 5) {
                    frappe.msgprint({
                        title: __('Claim Remarks Required'),
                        message: __('📝 <b>Mandatory Requirement</b>:<br>Please enter why you are claiming these expenses in the <b>Claim Remarks / Reason for Expense</b> field (at least 5 characters) before submitting.'),
                        indicator: 'red'
                    });
                    frm.scroll_to_field('claim_remarks');
                    return;
                }

                const cat = frm.doc.claim_category || 'General Expense';

                if (cat === 'Team Lunch / Outing') {
                    if (!frm.doc.participants || frm.doc.participants.length === 0) {
                        frappe.msgprint({
                            title: __('Missing Participants'),
                            message: __('👥 <b>Mandatory Requirement</b>:<br>Please add at least one employee in the <b>Team Participants Table</b> before submitting.'),
                            indicator: 'red'
                        });
                        frm.scroll_to_field('participants');
                        return;
                    }
                    if (!frm.doc.activity_photo) {
                        frappe.msgprint({
                            title: __('Missing Group Photo Proof'),
                            message: __('📸 <b>Mandatory Policy Requirement (ACM-QTB-1.0)</b>:<br>Please click <b>Attach</b> on <b>Team Group Photo (Mandatory Participation Proof)</b> to upload the photo proof of your team event before submitting.'),
                            indicator: 'red'
                        });
                        frm.scroll_to_field('activity_photo');
                        return;
                    }
                    if (!frm.doc.expense_lines || frm.doc.expense_lines.length === 0) {
                        frappe.msgprint({
                            title: __('Missing Bill Proof'),
                            message: __('🧾 Please add the dining/food bill under <b>Expense Lines</b> and attach the receipt.'),
                            indicator: 'red'
                        });
                        frm.scroll_to_field('expense_lines');
                        return;
                    }
                } else if (cat === 'Client Visit Travel') {
                    if (!frm.doc.client_visit_legs || frm.doc.client_visit_legs.length === 0) {
                        frappe.msgprint({
                            title: __('Missing Travel Stops'),
                            message: __('🚗 <b>Mandatory Requirement</b>:<br>Please add at least one route stop under <b>Client Visits & Multi-Stop Travel</b> before submitting.'),
                            indicator: 'red'
                        });
                        frm.scroll_to_field('client_visit_legs');
                        return;
                    }
                    if (!frm.doc.pre_travel_request && !frm.doc.pre_approval_attachment) {
                        frappe.msgprint({
                            title: __('Pre-Approval Required'),
                            message: __('📋 <b>Mandatory Travel Authorization</b>:<br>For Client Visit Travel, you must either:<br>1. Select an Approved <b>Pre Travel Request</b>, OR<br>2. Upload a <b>Pre-Approval Screenshot Attachment</b>.'),
                            indicator: 'red'
                        });
                        frm.scroll_to_field('pre_travel_request');
                        return;
                    }
                } else if (cat === 'Dinner Allowance') {
                    // Dinner Allowance does NOT require expense lines or bills (fixed overtime allowance with swipe-out time)
                    if (!frm.doc.swipe_out_time) {
                        frappe.msgprint({
                            title: __('Swipe-Out Time Required'),
                            message: __('⏰ <b>Late Night Dinner Allowance</b>:<br>Please enter your <b>Swipe-Out / Shift End Time</b> before submitting.'),
                            indicator: 'red'
                        });
                        frm.scroll_to_field('swipe_out_time');
                        return;
                    }
                } else {
                    // General Expense, Branch Expense
                    if (!frm.doc.expense_lines || frm.doc.expense_lines.length === 0) {
                        frappe.msgprint({
                            title: __('Missing Expense Lines'),
                            message: __('🧾 <b>Mandatory Requirement</b>:<br>Please add at least one line item under <b>Expense Lines</b> with the amount and receipt proof before submitting.'),
                            indicator: 'red'
                        });
                        frm.scroll_to_field('expense_lines');
                        return;
                    }
                }

                // Verify receipts attached on all expense lines
                if (frm.doc.expense_lines && frm.doc.expense_lines.length > 0) {
                    for (let i = 0; i < frm.doc.expense_lines.length; i++) {
                        const row = frm.doc.expense_lines[i];
                        if (!row.amount || row.amount <= 0) {
                            frappe.msgprint({
                                title: __('Invalid Amount'),
                                message: __('⚠️ Expense Row #' + (i + 1) + ': Claim amount must be greater than zero.'),
                                indicator: 'red'
                            });
                            frm.scroll_to_field('expense_lines');
                            return;
                        }
                        if (!row.receipt_attachment) {
                            frappe.msgprint({
                                title: __('Missing Bill Receipt'),
                                message: __('🧾 <b>Mandatory Bill Proof</b>:<br>Expense Row #' + (i + 1) + ' (' + (row.merchant_name || row.expense_type || 'Item') + ' - ₹' + row.amount + ') is missing its bill receipt.<br><br>Please click <b>Attach</b> on that row to upload the proof before submitting.'),
                                indicator: 'red'
                            });
                            frm.scroll_to_field('expense_lines');
                            return;
                        }
                    }
                }

                frappe.confirm(__('Are you sure you want to submit claim #{0} for approval?', [frm.doc.name]), function() {
                    const do_submit = () => {
                        frappe.call({
                            method: 'ap_automation.services.employee_expense_approval_service.submit_claim',
                            args: { voucher_name: frm.doc.name },
                            freeze: true,
                            freeze_message: __('Submitting Claim for Manager Review...'),
                            callback: function(r) {
                                if (r.message && r.message.status === 'SUCCESS') {
                                    frappe.show_alert({ message: r.message.message, indicator: 'green' });
                                    frm.reload_doc();
                                }
                            },
                            error: function(r) {
                                // Explicitly display error alert if server returned an exception
                                if (r && r.message) {
                                    frappe.msgprint({
                                        title: __('Submission Failed'),
                                        message: r.message,
                                        indicator: 'red'
                                    });
                                }
                            }
                        });
                    };

                    if (frm.is_dirty()) {
                        frm.save().then(() => do_submit());
                    } else {
                        do_submit();
                    }
                });
            }).addClass('btn-primary');
        }

        // 1B. Resubmit Corrected Claim (When Claim is Returned / Disputed / Rejected)
        const is_returned_to_emp = [
            'Returned to Employee', 'Disputed', 'Pending Employee Resubmission', 'Returned for Correction', 'Returned', 'Rejected'
        ].includes(status) || (status && status.startsWith('Returned'));

        if (is_returned_to_emp && (is_owner || is_system_mgr || frappe.session.user === frm.doc.owner)) {
            frm.add_custom_button(__('🚀 Resubmit Corrected Claim'), function() {
                // Pre-validation
                if (!frm.doc.employee) {
                    frappe.msgprint({
                        title: __('Missing Employee'),
                        message: __('⚠️ Please select an <b>Employee ID</b> before submitting.'),
                        indicator: 'red'
                    });
                    frm.scroll_to_field('employee');
                    return;
                }

                const cat = frm.doc.claim_category || 'General Expense';
                if (cat === 'Team Lunch / Outing') {
                    if (!frm.doc.participants || frm.doc.participants.length === 0) {
                        frappe.msgprint({
                            title: __('Missing Participants'),
                            message: __('👥 <b>Mandatory Requirement</b>:<br>Please add at least one employee in the <b>Team Participants Table</b> before resubmitting.'),
                            indicator: 'red'
                        });
                        frm.scroll_to_field('participants');
                        return;
                    }
                } else if (cat !== 'Client Visit Travel' && cat !== 'Dinner Allowance') {
                    const lines = frm.doc.expense_lines || [];
                    if (lines.length === 0) {
                        frappe.msgprint({
                            title: __('Missing Bill Lines'),
                            message: __('🧾 Please add at least one expense line before resubmitting.'),
                            indicator: 'red'
                        });
                        frm.scroll_to_field('expense_lines');
                        return;
                    }
                }

                const do_resubmit = () => {
                    frappe.call({
                        method: 'ap_automation.services.employee_expense_approval_service.resubmit_claim_smart',
                        args: { voucher_name: frm.doc.name },
                        freeze: true,
                        freeze_message: __('Resubmitting Corrected Claim...'),
                        callback: function(r) {
                            if (r.message && r.message.status === 'SUCCESS') {
                                frappe.show_alert({ message: r.message.message, indicator: 'green' });
                                frm.reload_doc();
                            }
                        }
                    });
                };

                if (frm.is_dirty()) {
                    frm.save().then(() => do_resubmit());
                } else {
                    do_resubmit();
                }
            }).addClass('btn-primary').css({ 'background-color': '#059669', 'border-color': '#047857', 'color': '#ffffff', 'font-weight': '700' });
        }

        // 2. Manager Approval Stage
        if (['Pending Manager Approval', 'Pending Manager'].includes(status)) {
            if (is_manager) {
                frm.add_custom_button(__('✅ Approve as Manager'), function() {
                    frappe.prompt([
                        { fieldname: 'comments', fieldtype: 'Small Text', label: __('Approval Notes (Optional)') }
                    ], function(values) {
                        frappe.call({
                            method: 'ap_automation.services.employee_expense_approval_service.approve_manager',
                            args: { voucher_name: frm.doc.name, comments: values.comments },
                            freeze: true,
                            freeze_message: __('Recording Manager Approval...'),
                            callback: function(r) {
                                if (r.message && r.message.status === 'SUCCESS') {
                                    frappe.show_alert({ message: r.message.message, indicator: 'green' });
                                    frm.reload_doc();
                                }
                            }
                        });
                    }, __('Manager Approval'), __('Approve'));
                }).addClass('btn-success');

                frm.trigger('add_reject_button');
            }
        }

        // 3. Receptionist Verification Stage
        if (['Pending Receptionist', 'Pending Receptionist Verification'].includes(status)) {
            if (user_roles.includes('Receptionist') || is_system_mgr) {
                frm.add_custom_button(__('✅ Approve as Receptionist'), function() {
                    frappe.prompt([
                        { fieldname: 'comments', fieldtype: 'Small Text', label: __('Verification Remarks (Optional)') }
                    ], function(values) {
                        frappe.call({
                            method: 'ap_automation.services.employee_expense_approval_service.verify_receptionist',
                            args: { voucher_name: frm.doc.name, comments: values.comments },
                            freeze: true,
                            freeze_message: __('Verifying Physical Proofs...'),
                            callback: function(r) {
                                if (r.message && r.message.status === 'SUCCESS') {
                                    frappe.show_alert({ message: r.message.message, indicator: 'green' });
                                    frm.reload_doc();
                                }
                            }
                        });
                    }, __('Receptionist Approval'), __('Approve'));
                }).addClass('btn-success');

                frm.trigger('add_reject_button');
            }
        }

        // 4. Admin L1 Review Stage
        if (['Pending Admin L1', 'Pending Admin L1 Review'].includes(status)) {
            if (user_roles.includes('Admin L1 Approver') || is_system_mgr) {
                frm.add_custom_button(__('🔍 Admin L1 Sign-Off'), function() {
                    frappe.prompt([
                        { fieldname: 'comments', fieldtype: 'Small Text', label: __('Admin L1 Notes (Optional)') }
                    ], function(values) {
                        frappe.call({
                            method: 'ap_automation.services.employee_expense_approval_service.approve_admin_l1',
                            args: { voucher_name: frm.doc.name, comments: values.comments },
                            freeze: true,
                            freeze_message: __('Signing Off Admin L1...'),
                            callback: function(r) {
                                if (r.message && r.message.status === 'SUCCESS') {
                                    frappe.show_alert({ message: r.message.message, indicator: 'green' });
                                    frm.reload_doc();
                                }
                            }
                        });
                    }, __('Admin L1 Review'), __('Sign Off'));
                }).addClass('btn-primary');

                frm.trigger('add_reject_button');
            }
        }

        // 5. Admin L2 Authorization Stage
        if (['Pending Admin L2', 'Pending Admin L2 Sign-Off'].includes(status)) {
            if (user_roles.includes('Admin L2 Approver') || is_system_mgr) {
                frm.add_custom_button(__('🛡️ Admin L2 Authorization'), function() {
                    frappe.prompt([
                        { fieldname: 'comments', fieldtype: 'Small Text', label: __('Admin L2 Notes (Optional)') }
                    ], function(values) {
                        frappe.call({
                            method: 'ap_automation.services.employee_expense_approval_service.approve_admin_l2',
                            args: { voucher_name: frm.doc.name, comments: values.comments },
                            freeze: true,
                            freeze_message: __('Authorizing Admin L2...'),
                            callback: function(r) {
                                if (r.message && r.message.status === 'SUCCESS') {
                                    frappe.show_alert({ message: r.message.message, indicator: 'green' });
                                    frm.reload_doc();
                                }
                            }
                        });
                    }, __('Admin L2 Sign-Off'), __('Sign Off'));
                }).addClass('btn-primary');

                frm.trigger('add_reject_button');
            }
        }

        // 6. Accounts L1 Audit Stage
        if (['Pending Accounts L1', 'Pending Accounts L1 Audit'].includes(status)) {
            if (user_roles.includes('Accounts L1 Auditor') || is_system_mgr) {
                frm.add_custom_button(__('📊 Audit & Sanction (Accounts L1)'), function() {
                    frappe.prompt([
                        {
                            fieldname: 'sanctioned_amount',
                            fieldtype: 'Currency',
                            label: __('Sanctioned Amount (INR)'),
                            default: frm.doc.total_claim_amount,
                            reqd: 1
                        },
                        { fieldname: 'comments', fieldtype: 'Small Text', label: __('Audit Findings / Deductions (Optional)') }
                    ], function(values) {
                        frappe.call({
                            method: 'ap_automation.services.employee_expense_approval_service.audit_accounts_l1',
                            args: {
                                voucher_name: frm.doc.name,
                                sanctioned_amount: values.sanctioned_amount,
                                comments: values.comments
                            },
                            freeze: true,
                            freeze_message: __('Auditing & Passing to Accounts L2...'),
                            callback: function(r) {
                                if (r.message && r.message.status === 'SUCCESS') {
                                    frappe.show_alert({ message: r.message.message, indicator: 'green' });
                                    frm.reload_doc();
                                }
                            }
                        });
                    }, __('Accounts L1 Audit'), __('Audit & Pass'));
                }).addClass('btn-warning');

                frm.trigger('add_reject_button');
            }
        }

        // 7. Accounts L2 Verification Stage
        if (['Pending Accounts L2', 'Pending Director L2 Sanction'].includes(status)) {
            if (user_roles.includes('Accounts Director') || user_roles.includes('AP Director') || user_roles.includes('Accounts Manager') || is_system_mgr) {
                frm.add_custom_button(__('🏦 Final Sanction (Accounts L2)'), function() {
                    const execute_sanction_flow = function() {
                        frappe.prompt([
                            { fieldname: 'comments', fieldtype: 'Small Text', label: __('Sanction Notes (Optional)') }
                        ], function(values) {
                            frappe.call({
                                method: 'ap_automation.services.employee_expense_approval_service.sanction_accounts_l2',
                                args: { voucher_name: frm.doc.name, comments: values.comments },
                                freeze: true,
                                freeze_message: __('Finalizing Approval for Payment...'),
                                callback: function(r) {
                                    if (r.message && r.message.status === 'SUCCESS') {
                                        frappe.show_alert({ message: r.message.message, indicator: 'green' });
                                        frm.reload_doc();
                                    }
                                }
                            });
                        }, __('Accounts L2 Final Sanction'), __('Authorize Payment'));
                    };

                    if (window.APClarificationThread && typeof window.APClarificationThread.checkUnresolvedQueries === 'function') {
                        window.APClarificationThread.checkUnresolvedQueries(frm, execute_sanction_flow);
                    } else {
                        execute_sanction_flow();
                    }
                }).addClass('btn-success');

                frm.trigger('add_reject_button');
            }
        }

        // 8. Payment Release Stage
        if (['Approved for Payment', 'Included in Batch'].includes(status)) {
            if (user_roles.includes('Payment Releaser') || user_roles.includes('Accounts Director') || user_roles.includes('AP Director') || user_roles.includes('Accounts Manager') || is_system_mgr) {
                frm.add_custom_button(__('💳 Release Payment'), function() {
                    frappe.prompt([
                        { fieldname: 'payment_reference', fieldtype: 'Data', label: __('Payment Ref / UTR #'), reqd: 1, default: 'UTR-' + frappe.datetime.now_datetime().replace(/[-: ]/g, '') },
                        { fieldname: 'comments', fieldtype: 'Small Text', label: __('Disbursal Remarks (Optional)') }
                    ], function(values) {
                        frappe.call({
                            method: 'ap_automation.services.employee_expense_approval_service.release_payment',
                            args: { voucher_name: frm.doc.name, payment_reference: values.payment_reference, comments: values.comments },
                            freeze: true,
                            freeze_message: __('Disbursing Payout...'),
                            callback: function(r) {
                                if (r.message && r.message.status === 'SUCCESS') {
                                    frappe.show_alert({ message: r.message.message, indicator: 'green' });
                                    frm.reload_doc();
                                }
                            }
                        });
                    }, __('Release Payment / Payout'), __('Disburse Payment'));
                }).addClass('btn-primary');
            }
        }
    },

    add_reject_button: function(frm) {
        frm.add_custom_button(__('❌ Reject / Return Claim'), function() {
            const can_return_l1 = (
                frappe.session.user === 'Administrator' ||
                frappe.user.has_role(['Accounts Director', 'AP Director', 'Accounts Manager', 'System Manager']) ||
                ['Pending Accounts L2', 'Pending Director L2 Sanction', 'L1 Verified', 'Approved for Payment'].includes(frm.doc.status)
            );
            const action_opts = can_return_l1
                ? ['Return to Accounts L1 (Gokul)', 'Return to Receptionist', 'Return to Employee for Correction', 'Reject Permanently']
                : ['Return to Employee for Correction', 'Return to Receptionist', 'Return to Accounts L1 (Gokul)', 'Reject Permanently'];
            const d = new frappe.ui.Dialog({
                title: __('Reject / Return Decision — ') + frm.doc.name,
                fields: [
                    {
                        fieldname: 'action_type',
                        fieldtype: 'Select',
                        label: __('Review Action'),
                        options: action_opts,
                        default: can_return_l1 ? 'Return to Accounts L1 (Gokul)' : 'Return to Employee for Correction',
                        reqd: 1
                    },
                    {
                        fieldname: 'reason',
                        fieldtype: 'Small Text',
                        label: __('Overall Reason / Correction Instructions'),
                        reqd: 1
                    },
                    {
                        fieldname: 'sb_erc_line_rej',
                        fieldtype: 'Section Break',
                        label: __('Line-Item Rejection Comments (Optional — tick specific expense lines to flag & comment)')
                    },
                    {
                        fieldname: 'line_rejection_html',
                        fieldtype: 'HTML'
                    }
                ],
                primary_action_label: __('Confirm Decision'),
                primary_action(values) {
                    let return_to = 'Employee';
                    if (values.action_type === 'Return to Accounts L1 (Gokul)') return_to = 'Accounts L1';
                    else if (values.action_type === 'Return to Receptionist') return_to = 'Receptionist';
                    else if (values.action_type === 'Reject Permanently') return_to = 'REJECT';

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
                        method: 'ap_automation.services.employee_expense_approval_service.reject_claim_flexible',
                        args: {
                            voucher_name: frm.doc.name,
                            reason: values.reason,
                            return_to: return_to,
                            line_rejections: JSON.stringify(line_rejections)
                        },
                        freeze: true,
                        freeze_message: (return_to === 'Employee') ? __('Returning Claim...') : __('Rejecting Claim...'),
                        callback: function(r) {
                            if (r.message && r.message.status === 'SUCCESS') {
                                frappe.show_alert({ message: r.message.message, indicator: 'orange' });
                                frm.reload_doc();
                            }
                        }
                    });
                }
            });
            const _elines = frm.doc.expense_lines || [];
            if (_elines.length && d.fields_dict.line_rejection_html) {
                let html = '<div style="max-height:220px;overflow-y:auto;border:1px solid #e2e8f0;border-radius:8px;padding:8px;background:#f8fafc;">';
                _elines.forEach(r => {
                    const is_flagged = cint(r.is_disputed) === 1;
                    const pre_txt = frappe.utils.escape_html(r.dispute_reason || '');
                    const lbl = `Row #${r.idx}: <b>${frappe.utils.escape_html(r.expense_type || 'Expense')}</b> — ${frappe.utils.escape_html((r.description || '').slice(0, 45))} | ₹${flt(r.amount || 0).toLocaleString('en-IN')}`;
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
        }).addClass('btn-danger');
    },

    setup_receipt_gallery_and_tools: function(frm) {
        if (frm.is_new()) return;

        // Render Reporting Manager / Department Approval Verification Card for Finance & Accounts
        if (frm.$wrapper) {
            frm.$wrapper.find('.ap-reimb-mgr-approval-card').remove();
            const trail = frm.doc.approval_trail || [];
            const mgr_row = trail.find(t => {
                const lvl = String(t.level_name || '');
                const is_sub = /submission|submitted|employee claim/i.test(lvl);
                return !is_sub &&
                    ['APPROVED', 'VERIFIED'].includes(String(t.action || '').toUpperCase()) &&
                    (/manager|hod|department/i.test(lvl) || cint(t.level_number) === 2);
            });
            const dept = frappe.utils.escape_html(frm.doc.department || 'Not Specified');
            const mgr_name = frappe.utils.escape_html(
                (mgr_row && mgr_row.action_taken_by) || frm.doc.manager_approver || frm.doc.manager_user_id || frm.doc.reporting_manager || 'Not Mapped'
            );
            const ts = mgr_row && mgr_row.action_timestamp ? frappe.datetime.str_to_user(mgr_row.action_timestamp) : '';
            const rem = mgr_row && mgr_row.remarks ? frappe.utils.escape_html(mgr_row.remarks) : '';
            const pre_link = frm.doc.pre_approval_attachment
                ? `<a href="${frm.doc.pre_approval_attachment}" target="_blank" style="margin-left:10px;font-weight:700;color:#1d4ed8;text-decoration:underline;">📎 View Pre-Approval Proof</a>`
                : '';
            const batch_badge = frm.doc.weekly_audit_batch
                ? `<a href="/app/weekly-accounts-audit-batch/${encodeURIComponent(frm.doc.weekly_audit_batch)}" style="margin-left:10px;padding:2px 8px;border-radius:12px;background:#dcfce7;border:1px solid #86efac;color:#166534;font-weight:700;font-size:11.5px;text-decoration:none;">📦 Batch: ${frappe.utils.escape_html(frm.doc.weekly_audit_batch)}</a>`
                : '';

            const card_html = mgr_row ? `
                <div class="ap-reimb-mgr-approval-card" style="margin: 8px 0 12px 0; padding: 10px 14px; border-radius: 9px; background: #f0fdf4; border: 1px solid #86efac; border-left: 4px solid #16a34a; color: #14532d; font-size: 12.5px; display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px;">
                    <div>
                        <span style="font-weight: 800;">✅ Reporting Manager / Dept Approved:</span>
                        <b>${mgr_name}</b> &nbsp;|&nbsp; Dept: <b>${dept}</b>${ts ? ` &nbsp;|&nbsp; Approved On: <b>${ts}</b>` : ''}${pre_link}${batch_badge}
                        ${rem ? `<div style="margin-top: 3px; color: #166534; font-size: 12px;">💬 Manager Remarks: "${rem}"</div>` : ''}
                    </div>
                </div>
            ` : `
                <div class="ap-reimb-mgr-approval-card" style="margin: 8px 0 12px 0; padding: 9px 14px; border-radius: 9px; background: #fffbeb; border: 1px solid #fde68a; border-left: 4px solid #d97706; color: #78350f; font-size: 12.5px;">
                    <span style="font-weight: 800;">⏳ Reporting Manager / Dept Approval:</span>
                    Manager: <b>${mgr_name}</b> &nbsp;|&nbsp; Dept: <b>${dept}</b> &nbsp;|&nbsp; Status: <b>${frappe.utils.escape_html(frm.doc.status || 'Draft')}</b>${pre_link}
                </div>
            `;
            const $fl = frm.$wrapper.find('.form-layout').first();
            if ($fl.length) $fl.prepend(card_html);
        }

        // Extract attachments for top bar view button
        let atts = [];
        if (typeof window.APReceiptGallery !== 'undefined' && typeof window.APReceiptGallery.extractLocalAttachments === 'function') {
            atts = window.APReceiptGallery.extractLocalAttachments(frm);
        } else {
            (frm.doc.expense_lines || []).forEach(row => {
                if (row.receipt_attachment) atts.push(row.receipt_attachment);
            });
            (frm.doc.client_visit_legs || []).forEach(row => {
                if (row.receipt_attachment) atts.push(row.receipt_attachment);
            });
            if (frm.doc.activity_photo) atts.push(frm.doc.activity_photo);
            if (frm.doc.pre_approval_attachment) atts.push(frm.doc.pre_approval_attachment);
        }

        if (atts.length > 0) {
            frm.add_custom_button(__(`👁️ View Receipts (${atts.length})`), function() {
                open_unified_receipt_gallery(frm, 0);
            });

            frm.add_custom_button(__('📦 Download ZIP'), function() {
                const url = `/api/method/ap_automation.services.attachment_service.download_all_claim_attachments_zip?doctype=${encodeURIComponent(frm.doc.doctype)}&docname=${encodeURIComponent(frm.doc.name)}`;
                window.open(url, '_blank');
            });
        }

        // Download Voucher Excel Button
        frm.add_custom_button(__('📥 Download Voucher (Excel)'), function() {
            const url = `/api/method/ap_automation.services.reimbursement_excel_generator.download_reimbursement_excel?voucher_name=${encodeURIComponent(frm.doc.name)}`;
            window.open(url, '_blank');
        });

        // POST-DIRECTOR APPROVAL: Official IDFC Bank Bulk Disbursal Template (.xlsx)
        const post_director_statuses = [
            'Approved for Payment',
            'Ready for Payment Batch',
            'Queued in Batch',
            'Queued in Admin Batch',
            'Paid via Bank Transfer',
            'Paid'
        ];
        if (post_director_statuses.includes(status)) {
            frm.add_custom_button(__('🏛️ IDFC Bank Disbursal Excel (.xlsx)'), function() {
                window.open(`/api/method/ap_automation.services.idfc_bank_excel_generator.download_idfc_employee_reimbursement_excel?voucher_name=${encodeURIComponent(frm.doc.name)}`, '_blank');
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
        if (post_director_statuses.includes(status) && status !== 'Paid' && status !== 'Paid via Bank Transfer') {
            const is_release_sent = frm.doc.payment_release_notified === 1;

            if (!is_release_sent) {
                frm.add_custom_button(__('📤 Payment Release'), function () {
                    frappe.confirm(
                        __('Have you uploaded the IDFC Excel disbursal file to the IDFC Netbanking Corporate Portal?<br><br>Click <b>Yes</b> to notify the designated <b>Payment Releaser (AP Director)</b> to authorize and release payment.'),
                        function () {
                            frappe.call({
                                method: 'ap_automation.ap_automation.doctype.employee_reimbursement_claim.employee_reimbursement_claim.trigger_reimbursement_payment_release_notification',
                                args: {
                                    claim_name: frm.doc.name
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

        if (typeof window.APClarificationThread !== 'undefined') {
            window.APClarificationThread.render(frm);
        }
    },

    calculate_totals: function(frm) {
        let total = 0.0;
        const cat = frm.doc.claim_category;

        if (cat === 'Client Visit Travel') {
            const mileage = parseFloat(frm.doc.total_leg_mileage_amount || 0.0);
            const tolls = parseFloat(frm.doc.total_toll_parking_amount || 0.0);
            let per_diem = 0.0;
            if (frm.doc.is_per_diem_claimed) {
                per_diem = parseFloat(frm.doc.per_diem_amount || 0.0);
            }
            total = mileage + tolls + per_diem;
        } else if (cat === 'Dinner Allowance') {
            let bill_amount = 0.0;
            (frm.doc.expense_lines || []).forEach(row => {
                bill_amount += parseFloat(row.amount || 0.0);
            });
            const dinner_rate = parseFloat(frm.doc.dinner_allowance_amount || 200.0);
            total = bill_amount > 0 ? bill_amount : dinner_rate;
        } else if (cat === 'Team Lunch / Outing') {
            let bill_amount = 0.0;
            (frm.doc.expense_lines || []).forEach(row => {
                bill_amount += parseFloat(row.amount || 0.0);
            });
            const capped = parseFloat(frm.doc.capped_claim_amount || 0.0);
            if (frm.doc.participants && frm.doc.participants.length > 0 && capped > 0) {
                total = Math.min(bill_amount, capped);
            } else {
                total = bill_amount;
            }
        } else {
            (frm.doc.expense_lines || []).forEach(row => {
                total += parseFloat(row.amount || 0.0);
            });
            if (frm.doc.is_per_diem_claimed) {
                total += parseFloat(frm.doc.per_diem_amount || 0.0);
            }
        }

        const rounded_total = Math.round(total * 100) / 100;
        
        // Guard against marking the form dirty on load if values are already equal
        if (Math.abs(parseFloat(frm.doc.total_claim_amount || 0.0) - rounded_total) > 0.001) {
            frm.set_value('total_claim_amount', rounded_total);
        }
        if (Math.abs(parseFloat(frm.doc.net_payable_amount || 0.0) - rounded_total) > 0.001) {
            frm.set_value('net_payable_amount', rounded_total);
        }
        render_company_wise_summary(frm);
    }
});

// Child Table Event Handlers for Expense Lines
frappe.ui.form.on('Employee Reimbursement Line', {
    amount: function(frm, cdt, cdn) {
        frm.trigger('calculate_totals');
    },
    company: function(frm) {
        render_company_wise_summary(frm);
    },
    is_disputed: function(frm) {
        render_company_wise_summary(frm);
    },
    expense_lines_remove: function(frm) {
        frm.trigger('calculate_totals');
        setTimeout(() => bind_custom_grid_uploaders(frm), 200);
    },
    expense_lines_add: function(frm, cdt, cdn) {
        const row = locals[cdt][cdn];
        if (is_company_line_category(frm) && !row.company && frm.doc.company) {
            frappe.model.set_value(cdt, cdn, 'company', frm.doc.company);
        }
        if (frm.doc.claim_category === 'Branch Expense & Maintenance') {
            if (!row.branch_expense_category) {
                frappe.model.set_value(cdt, cdn, 'branch_expense_category', frm.doc.branch_expense_category || 'Housekeeping Materials');
            }
            if (!row.payment_mode_used) {
                frappe.model.set_value(cdt, cdn, 'payment_mode_used', frm.doc.payment_mode_used || 'GPAY / UPI');
            }
        }
        frm.trigger('calculate_totals');
        setTimeout(() => bind_custom_grid_uploaders(frm), 200);
        setup_expense_subtype_query(frm);
        toggle_branch_expense_column(frm);
        toggle_line_company_column(frm);
        render_company_wise_summary(frm);
    },
    form_render: function(frm) {
        setTimeout(() => bind_custom_grid_uploaders(frm), 200);
    }
});

// Child Table Event Handlers for Client Visit Legs
frappe.ui.form.on('Employee Client Visit Leg', {
    distance_km: function(frm, cdt, cdn) {
        calculate_single_leg_mileage(frm, cdt, cdn);
    },
    mode_of_travel: function(frm, cdt, cdn) {
        calculate_single_leg_mileage(frm, cdt, cdn);
    },
    city_tier: function(frm, cdt, cdn) {
        calculate_single_leg_mileage(frm, cdt, cdn);
    },
    toll_parking_amount: function(frm, cdt, cdn) {
        update_multi_leg_travel_calculations(frm);
    },
    client_visit_legs_remove: function(frm) {
        update_multi_leg_travel_calculations(frm);
        setTimeout(() => bind_custom_grid_uploaders(frm), 200);
    },
    client_visit_legs_add: function(frm) {
        update_multi_leg_travel_calculations(frm);
        setTimeout(() => bind_custom_grid_uploaders(frm), 200);
    },
    form_render: function(frm) {
        setTimeout(() => bind_custom_grid_uploaders(frm), 200);
    }
});

// Child Table Event Handlers for Flexible Per Diem Days
frappe.ui.form.on('Employee Per Diem Day', {
    claim_breakfast: function(frm, cdt, cdn) {
        recalculate_single_per_diem_row(frm, cdt, cdn);
    },
    claim_lunch: function(frm, cdt, cdn) {
        recalculate_single_per_diem_row(frm, cdt, cdn);
    },
    claim_dinner: function(frm, cdt, cdn) {
        recalculate_single_per_diem_row(frm, cdt, cdn);
    },
    travel_date: function(frm, cdt, cdn) {
        recalculate_single_per_diem_row(frm, cdt, cdn);
    },
    per_diem_breakdown_remove: function(frm) {
        update_multi_leg_travel_calculations(frm);
        frm.trigger('calculate_totals');
    }
});

// Child Table Event Handlers for Participants
frappe.ui.form.on('Employee Reimbursement Participant', {
    employee_id: function(frm, cdt, cdn) {
        const row = locals[cdt][cdn];
        if (row.employee_id) {
            frappe.call({
                method: 'ap_automation.services.team_bonding_wallet_service.get_employee_team_lunch_wallet',
                args: {
                    employee_id: row.employee_id,
                    activity_date: frm.doc.activity_date || frappe.datetime.get_today()
                },
                callback: function(r) {
                    if (r.message && r.message.status === 'SUCCESS') {
                        const data = r.message.data;
                        frappe.model.set_value(cdt, cdn, 'employee_name', data.employee_name);
                        if (data.department) frappe.model.set_value(cdt, cdn, 'department', data.department);
                        if (data.branch_location) frappe.model.set_value(cdt, cdn, 'branch_location', data.branch_location);
                        frappe.model.set_value(cdt, cdn, 'quarterly_cap', data.quarterly_cap);
                        frappe.model.set_value(cdt, cdn, 'utilized_in_quarter', data.utilized_in_quarter);
                        frappe.model.set_value(cdt, cdn, 'available_balance', data.available_balance);
                        if (data.wallet_status) frappe.model.set_value(cdt, cdn, 'wallet_status', data.wallet_status);
                        update_team_lunch_calculations(frm);
                    }
                }
            });
        }
    },
    participants_remove: function(frm) {
        update_team_lunch_calculations(frm);
    },
    participants_add: function(frm) {
        setup_team_participants_query(frm);
        update_team_lunch_calculations(frm);
    }
});

// --------------------------------------------------------------------------------------
// IN-GRID PHOTO UPLOADER & RECEIPT BADGE (READ-ONLY & EDITABLE)
// --------------------------------------------------------------------------------------
// Disable Frappe default auto-save on all parent Attach and Attach Image fields
// Global AP Automation Patch to strictly prevent auto-save on file attachment across parent & all child tables
(function() {
    const ap_claim_doctypes = [
        'Employee Reimbursement Claim',
        'Employee Client Visit Leg',
        'Employee Reimbursement Line',
        'Employee Reimbursement Participant'
    ];

    function is_ap_claim_context(ctrl) {
        if (!ctrl) return false;
        if (ctrl.doctype && ap_claim_doctypes.includes(ctrl.doctype)) return true;
        if (ctrl.frm && ctrl.frm.doctype && ap_claim_doctypes.includes(ctrl.frm.doctype)) return true;
        if (ctrl.grid && ctrl.grid.frm && ctrl.grid.frm.doctype && ap_claim_doctypes.includes(ctrl.grid.frm.doctype)) return true;
        if (ctrl.grid_row && ctrl.grid_row.frm && ctrl.grid_row.frm.doctype && ap_claim_doctypes.includes(ctrl.grid_row.frm.doctype)) return true;
        if (ctrl.form && ctrl.form.frm && ctrl.form.frm.doctype && ap_claim_doctypes.includes(ctrl.form.frm.doctype)) return true;
        if (cur_frm && cur_frm.doctype === 'Employee Reimbursement Claim') return true;
        return false;
    }

    if (frappe.ui && frappe.ui.form && frappe.ui.form.ControlAttach) {
        const orig_attach_complete = frappe.ui.form.ControlAttach.prototype.on_upload_complete;
        frappe.ui.form.ControlAttach.prototype.on_upload_complete = async function(attachment) {
            if (is_ap_claim_context(this)) {
                const target_frm = this.frm || (this.grid && this.grid.frm) || (this.grid_row && this.grid_row.frm) || cur_frm;
                if (this.parse_validate_and_set_in_model) {
                    await this.parse_validate_and_set_in_model(attachment.file_url);
                }
                if (target_frm && target_frm.attachments) {
                    target_frm.attachments.update_attachment(attachment);
                }
                this.set_value(attachment.file_url);
                if (target_frm) {
                    target_frm.dirty();
                }
                // STRICTLY NEVER call frm.save() on any AP claim attachment!
                return;
            }
            if (orig_attach_complete) {
                return orig_attach_complete.call(this, attachment);
            }
        };
    }

    if (frappe.ui && frappe.ui.form && frappe.ui.form.ControlAttachImage) {
        const orig_image_complete = frappe.ui.form.ControlAttachImage.prototype.on_upload_complete;
        frappe.ui.form.ControlAttachImage.prototype.on_upload_complete = async function(attachment) {
            if (is_ap_claim_context(this)) {
                const target_frm = this.frm || (this.grid && this.grid.frm) || (this.grid_row && this.grid_row.frm) || cur_frm;
                if (this.parse_validate_and_set_in_model) {
                    await this.parse_validate_and_set_in_model(attachment.file_url);
                }
                if (target_frm && target_frm.attachments) {
                    target_frm.attachments.update_attachment(attachment);
                }
                this.set_value(attachment.file_url);
                if (target_frm) {
                    target_frm.dirty();
                }
                // STRICTLY NEVER call frm.save() on any AP claim attachment!
                return;
            }
            if (orig_image_complete) {
                return orig_image_complete.call(this, attachment);
            }
        };
    }
})();

function disable_auto_save_on_attach(frm) {
    if (!frm || !frm.fields_dict) return;
    Object.keys(frm.fields_dict).forEach(fieldname => {
        const field = frm.fields_dict[fieldname];
        if (field && (field.df.fieldtype === 'Attach' || field.df.fieldtype === 'Attach Image')) {
            field.on_upload_complete = async function(attachment) {
                const file_url = attachment.file_url || (attachment.message && attachment.message.file_url);
                if (file_url) {
                    if (this.parse_validate_and_set_in_model) {
                        await this.parse_validate_and_set_in_model(file_url);
                    }
                    if (this.frm && this.frm.attachments) {
                        this.frm.attachments.update_attachment(attachment);
                    }
                    this.set_value(file_url);
                    if (this.frm) this.frm.dirty();
                }
            };
        }
    });
}

function bind_custom_grid_uploaders(frm) {
    if (!frm) return;
    const is_returned_to_emp = [
        'Returned to Employee', 'Disputed', 'Pending Employee Resubmission', 'Returned for Correction', 'Returned', 'Rejected'
    ].includes(frm.doc.status) || (frm.doc.status && frm.doc.status.startsWith('Returned'));
    const is_editable = frm.is_new() || !frm.doc.status || frm.doc.status === 'Draft' || is_returned_to_emp;

    const render_cell_badge = (cell, row_data, fieldname, badge_label, btn_label, is_optional, theme = 'green') => {
        if (!cell || !cell.length) return;
        const raw_val = row_data[fieldname] || null;
        const current_val = (raw_val && raw_val !== "undefined" && raw_val !== "null" && typeof raw_val === "string" && raw_val.trim().length > 0) ? raw_val.trim() : null;

        if (cell.attr('data-rendered-url') === (current_val || 'empty')) return;
        cell.attr('data-rendered-url', current_val || 'empty');
        cell.empty();

        if (current_val) {
            const remove_btn_html = is_editable ?
                `<span class="ap-remove-receipt" data-field="${fieldname}" style="color:#ef4444; font-weight:bold; font-size:14px; margin-left:4px; padding:0 2px; line-height:1; cursor:pointer;" title="Remove attachment">×</span>` : '';

            const is_pdf = current_val.toLowerCase().endsWith('.pdf');
            const img_preview_html = !is_pdf ?
                `<img src="${current_val}" width="20" height="20" alt="Receipt preview" loading="lazy" style="width:20px; height:20px; object-fit:cover; border-radius:3px;" onerror="this.style.display='none'" />` :
                `<span style="font-size:14px;">📄</span>`;

            let badge_bg = '#ecfdf5', badge_border = '#10b981', badge_color = '#065f46';
            if (theme === 'blue') {
                badge_bg = '#eff6ff'; badge_border = '#3b82f6'; badge_color = '#1d4ed8';
            } else if (theme === 'purple') {
                badge_bg = '#f5f3ff'; badge_border = '#8b5cf6'; badge_color = '#6d28d9';
            }

            const badge = $(`
                <div class="ap-attached-badge" style="display:inline-flex; align-items:center; gap:5px; background:${badge_bg}; border:1px solid ${badge_border}; border-radius:5px; padding:2px 7px; cursor:pointer;" title="Click to view full attachment">
                    ${img_preview_html}
                    <span style="font-size:11px; font-weight:700; color:${badge_color};">${badge_label}</span>
                    ${remove_btn_html}
                </div>
            `);
            badge.on('click', function (e) {
                e.stopPropagation();
                if ($(e.target).hasClass('ap-remove-receipt')) {
                    frappe.model.set_value(row_data.doctype, row_data.name, fieldname, '');
                    frm.trigger('calculate_totals');
                    setTimeout(() => bind_custom_grid_uploaders(frm), 150);
                } else {
                    open_unified_receipt_gallery(frm, row_data.idx ? row_data.idx - 1 : 0, row_data.parentfield);
                }
            });
            cell.append(badge);
        } else if (is_editable) {
            let btn_border = '1px dashed #86efac', btn_color = '#15803d', btn_bg = '#f0fdf4';
            if (theme === 'blue') {
                btn_border = '1px dashed #93c5fd'; btn_color = '#2563eb'; btn_bg = '#f0f9ff';
            } else if (theme === 'purple') {
                btn_border = '1px dashed #c4b5fd'; btn_color = '#7c3aed'; btn_bg = '#faf5ff';
            }
            const upload_btn = $(`
                <button type="button" aria-label="Upload ${badge_label}" class="btn btn-xs btn-default ap-upload-btn" style="border:${btn_border}; color:${btn_color}; font-size:11px; font-weight:600; padding:2px 7px; border-radius:4px; background:${btn_bg}; cursor:pointer;">
                    ${btn_label}
                </button>
            `);
            upload_btn.on('click', function (e) {
                e.stopPropagation();
                new frappe.ui.FileUploader({
                    folder: 'Home/Attachments',
                    on_success: (file_doc) => {
                        frappe.model.set_value(row_data.doctype, row_data.name, fieldname, file_doc.file_url);
                        frm.trigger('calculate_totals');
                        setTimeout(() => bind_custom_grid_uploaders(frm), 200);
                    }
                });
            });
            cell.append(upload_btn);
        } else {
            cell.html(`<span class="text-muted" style="font-size:11px;">${is_optional ? '-' : 'No Receipt'}</span>`);
        }
    };

    ['expense_lines', 'client_visit_legs'].forEach(grid_fieldname => {
        if (!frm.fields_dict[grid_fieldname] || !frm.fields_dict[grid_fieldname].grid) return;

        const grid = frm.fields_dict[grid_fieldname].grid;
        const grid_rows = (grid.wrapper || $(grid.parent)).find('.grid-body .grid-row');

        grid_rows.each(function (idx) {
            const row_elem = $(this);
            const row_data = (frm.doc[grid_fieldname] || [])[idx];
            if (!row_data) return;

            // 1. Mandatory Bill / Tax Receipt (Green)
            const bill_cell = row_elem.find('.grid-static-col[data-fieldname="receipt_attachment"]');
            render_cell_badge(bill_cell, row_data, 'receipt_attachment', '🧾 Bill Attached', '📷 Add Bill *', false, 'green');

            // 2. Optional Payment Proof / GPay (Blue)
            const pay_cell = row_elem.find('.grid-static-col[data-fieldname="payment_proof_attachment"]');
            render_cell_badge(pay_cell, row_data, 'payment_proof_attachment', '💳 GPay Attached', '💳 + GPay', true, 'blue');

            // 3. Optional Additional Supporting Proof (Purple)
            const extra_cell = row_elem.find('.grid-static-col[data-fieldname="additional_proof_attachment"]');
            render_cell_badge(extra_cell, row_data, 'additional_proof_attachment', '📎 Extra Attached', '📎 + Extra', true, 'purple');
        });
    });
}

function open_unified_receipt_gallery(frm, start_idx, grid_fieldname) {
    if (typeof window.APReceiptGallery !== 'undefined' && typeof window.APReceiptGallery.show === 'function') {
        window.APReceiptGallery.show(frm, { active_index: start_idx || 0 });
        return;
    }
    if (typeof window.APReceiptGallery !== 'undefined' && typeof window.APReceiptGallery.openModal === 'function') {
        const atts = window.APReceiptGallery.extractLocalAttachments(frm);
        if (atts && atts.length > 0) {
            window.APReceiptGallery.openModal(frm, atts, start_idx || 0);
            return;
        }
    }

    const atts = [];
    const rows = (frm.doc[grid_fieldname || 'expense_lines'] || []).concat(frm.doc.client_visit_legs || []);
    rows.forEach((row, idx) => {
        const row_merchant = row.merchant_name || row.client_name || 'Expense Line';
        const row_cat = row.expense_category || row.expense_type || 'General';
        const row_amt = parseFloat(row.amount || row.leg_amount || 0.0);
        const row_date = row.expense_date || frm.doc.posting_date || '';

        // 1. Primary Receipt
        if (row.receipt_attachment) {
            const clean_url = row.receipt_attachment.trim();
            const file_name = clean_url.split('/').pop();
            const ext = (file_name.lastIndexOf('.') !== -1 ? file_name.substring(file_name.lastIndexOf('.')).toLowerCase() : '');
            atts.push({
                row_idx: row.idx || (idx + 1),
                merchant: row_merchant,
                subtitle: 'Tax Invoice / Bill Proof',
                category: row_cat,
                amount: row_amt,
                date: row_date,
                file_url: clean_url,
                file_name: file_name,
                is_image: ['.png', '.jpg', '.jpeg', '.webp', '.gif', '.svg'].includes(ext),
                is_pdf: ext === '.pdf',
                extension: ext
            });
        }

        // 2. Payment Proof / GPay
        if (row.payment_proof_attachment) {
            const pay_url = row.payment_proof_attachment.trim();
            const pay_name = pay_url.split('/').pop();
            const pay_ext = (pay_name.lastIndexOf('.') !== -1 ? pay_name.substring(pay_name.lastIndexOf('.')).toLowerCase() : '');
            atts.push({
                row_idx: row.idx || (idx + 1),
                merchant: `Payment Proof (GPay/UPI) — ${row_merchant}`,
                subtitle: `GPay / UPI Payment Proof • ${row.payment_mode_used || 'Online'}`,
                category: 'Payment Confirmation (GPay/UPI)',
                amount: row_amt,
                date: row_date,
                file_url: pay_url,
                file_name: pay_name,
                is_image: ['.png', '.jpg', '.jpeg', '.webp', '.gif', '.svg'].includes(pay_ext),
                is_pdf: pay_ext === '.pdf',
                extension: pay_ext
            });
        }

        // 3. Additional Proof
        if (row.additional_proof_attachment) {
            const add_url = row.additional_proof_attachment.trim();
            const add_name = add_url.split('/').pop();
            const add_ext = (add_name.lastIndexOf('.') !== -1 ? add_name.substring(add_name.lastIndexOf('.')).toLowerCase() : '');
            atts.push({
                row_idx: row.idx || (idx + 1),
                merchant: `Supporting Proof — ${row_merchant}`,
                subtitle: 'Additional Bill / Page 2',
                category: 'Additional Supporting Proof',
                amount: row_amt,
                date: row_date,
                file_url: add_url,
                file_name: add_name,
                is_image: ['.png', '.jpg', '.jpeg', '.webp', '.gif', '.svg'].includes(add_ext),
                is_pdf: add_ext === '.pdf',
                extension: add_ext
            });
        }
    });

    if (frm.doc.activity_photo) {
        atts.push({
            row_idx: null,
            merchant: '📸 Activity Group Photo Proof',
            category: 'Team Engagement',
            amount: parseFloat(frm.doc.total_claim_amount || 0.0),
            date: frm.doc.activity_date || frm.doc.posting_date || '',
            file_url: frm.doc.activity_photo.trim(),
            file_name: frm.doc.activity_photo.split('/').pop(),
            is_image: true,
            is_pdf: false,
            extension: '.png'
        });
    }

    if (atts.length === 0) {
        frappe.msgprint(__('No receipts attached to this claim yet.'));
        return;
    }

    const cur = atts[start_idx >= 0 && start_idx < atts.length ? start_idx : 0];
    const d = new frappe.ui.Dialog({
        title: __('Proof & Receipt Gallery — ') + (frm.doc.name || __('Claim')),
        size: 'large',
        fields: [{
            fieldtype: 'HTML',
            fieldname: 'viewer_area',
            options: cur.is_pdf ?
                `<iframe src="${cur.file_url}" style="width:100%; height:520px; border:none;"></iframe>` :
                `<div style="text-align:center; padding:12px; background:#0f172a; border-radius:8px;"><img src="${cur.file_url}" style="max-width:100%; max-height:520px; border-radius:6px; box-shadow:0 4px 14px rgba(0,0,0,0.4);" /></div>`
        }]
    });
    d.show();
}

function render_unified_claim_header(frm) {
    let wrapper = null;
    if (frm.fields_dict['claim_visual_header_html'] && frm.fields_dict['claim_visual_header_html'].wrapper) {
        wrapper = frm.fields_dict['claim_visual_header_html'].wrapper;
    } else {
        let $existing = $(frm.layout.page).find('#ap-claim-header-mount');
        if (!$existing.length) {
            $existing = $('<div id="ap-claim-header-mount" style="margin-bottom: 15px;"></div>');
            $(frm.layout.page).find('.form-page').first().prepend($existing);
        }
        wrapper = $existing[0];
    }
    if (!wrapper) return;

    const current_cat = frm.doc.claim_category || 'General Expense';
    const is_returned_to_emp = [
        'Returned to Employee', 'Disputed', 'Pending Employee Resubmission', 'Returned for Correction', 'Returned', 'Rejected'
    ].includes(frm.doc.status) || (frm.doc.status && frm.doc.status.startsWith('Returned'));
    const is_editable = frm.is_new() || !frm.doc.status || frm.doc.status === 'Draft' || is_returned_to_emp;

    const categories = [
        { id: 'General Expense', title: 'General Expense', desc: 'Itemized Bill Proofs', icon: '📦' },
        { id: 'Client Visit Travel', title: 'Client Visit Travel', desc: 'Multi-Client Route & Mileage', icon: '🚗' },
        { id: 'Team Lunch / Outing', title: 'Team Bonding', desc: 'Individual Wallet Ledger', icon: '🍕' },
        { id: 'Dinner Allowance', title: 'Dinner Allowance', desc: 'Late Shift Cutoff', icon: '🌙' },
        { id: 'Branch Expense & Maintenance', title: 'Branch Expense', desc: 'Repairs & Operations', icon: '🏢' }
    ];

    let tabs_html = '<div class="ap-category-tabs-container">';
    categories.forEach(cat => {
        const is_active = (cat.id === current_cat);
        const active_cls = is_active ? 'tab-active' : '';
        tabs_html += `
            <div role="button" tabindex="0" aria-label="${cat.title} Expense Category" class="ap-category-tab-btn ${active_cls}" data-category="${cat.id}">
                <span class="tab-icon" aria-hidden="true">${cat.icon}</span>
                <div>
                    <div class="tab-title">${cat.title}</div>
                    <div class="tab-desc" style="color: #334155;">${cat.desc}</div>
                </div>
            </div>
        `;
    });
    tabs_html += '</div>';

    // Multi-Stage Progress Stepper
    const status = frm.doc.status || 'Draft';
    const stages = [
        { key: 'Draft', label: 'Draft / Prep', num: 1 },
        { key: 'Pending Manager', label: 'Manager Review', num: 2 },
        { key: 'Pending Receptionist', label: 'Reception Approval', num: 3 },
        { key: 'Pending Admin L1', label: 'Admin L1 Sign-Off', num: 4 },
        { key: 'Pending Admin L2', label: 'Admin L2 Auth', num: 5 },
        { key: 'Pending Accounts L1', label: 'Accounts Audit', num: 6 },
        { key: 'Pending Accounts L2', label: 'Final Sanction', num: 7 },
        { key: 'Approved for Payment', label: 'Payment Scheduled', num: 8 },
        { key: 'Settled', label: 'Settled / Paid', num: 9 }
    ];

    const stage_map = {
        'Draft': 1,
        'Pending Manager Approval': 2,
        'Pending Manager': 2,
        'Pending Receptionist Verification': 3,
        'Pending Receptionist': 3,
        'Pending Admin L1 Review': 4,
        'Pending Admin L1': 4,
        'Receptionist Verified': 4,
        'Queued in Admin Batch': 4,
        'Queued for Friday Admin Review': 4,
        'Pending Admin Batch': 4,
        'Pending Admin L2 Sign-Off': 5,
        'Pending Admin L2': 5,
        'Admin L2 Approved': 6,
        'Pending Accounts L1 Audit': 6,
        'Pending Accounts L1': 6,
        'Accounts L1 Verified': 7,
        'Pending Accounts Director': 7,
        'Pending Director L2 Sanction': 7,
        'Pending Accounts L2': 7,
        'Approved for Payment': 8,
        'Included in Batch': 8,
        'Queued for Payment Release': 8,
        'Settled': 9,
        'Paid': 9
    };

    const cur_num = stage_map[status] || 1;
    const is_rejected = (status === 'Rejected');
    const is_returned = (status === 'Returned to Employee');

    const active_stage_label = stages[cur_num - 1] ? stages[cur_num - 1].label : status;
    const mobile_status_color = is_rejected ? '#dc2626' : (is_returned ? '#d97706' : (cur_num >= 8 ? '#059669' : '#2563eb'));

    let stepper_html = `
        <div class="ap-mobile-stage-bar">
            <div style="display: flex; align-items: center; gap: 8px;">
                <span style="display: inline-block; width: 8px; height: 8px; border-radius: 50%; background: ${mobile_status_color};"></span>
                <span style="font-weight: 700; color: #0f172a;">Stage ${cur_num} of 9:</span>
                <span style="color: ${mobile_status_color}; font-weight: 700;">${active_stage_label}</span>
            </div>
            <span style="color: #64748b; font-size: 11px;">👉 Swipe flow</span>
        </div>
        <div class="ap-stepper-wrapper">
            <div class="ap-stepper-trail" role="list" aria-label="Claim Approval Progress">
    `;
    stages.forEach((stg, i) => {
        let cls = '';
        if (is_rejected && i === cur_num - 1) cls = 'step-rejected';
        else if (is_returned && i === 0) cls = 'step-returned';
        else if (stg.num < cur_num) cls = 'step-completed';
        else if (stg.num === cur_num) cls = 'step-active';

        stepper_html += `
            <div class="ap-step-item ${cls}" role="listitem" aria-label="Step ${stg.num}: ${stg.label}">
                <div class="ap-step-node" aria-hidden="true">${(stg.num < cur_num) ? '✓' : stg.num}</div>
                <div class="ap-step-label" style="color: #334155;">${stg.label}</div>
            </div>
        `;
    });
    stepper_html += '</div></div>';

    $(wrapper).html(stepper_html + tabs_html);

    // Auto-scroll stepper on mobile to current active stage
    setTimeout(() => {
        try {
            const active_el = $(wrapper).find('.step-active')[0] || $(wrapper).find('.step-rejected')[0] || $(wrapper).find('.step-returned')[0];
            if (active_el && typeof active_el.scrollIntoView === 'function') {
                active_el.scrollIntoView({ behavior: 'smooth', block: 'nearest', inline: 'center' });
            }
        } catch (e) {}
    }, 150);

    $(wrapper).find('.ap-category-tab-btn').on('click', function() {
        if (!is_editable) {
            frappe.show_alert({ message: __('Category cannot be changed once claim is in approval flow.'), indicator: 'orange' });
            return;
        }
        const selected_cat = $(this).attr('data-category');
        if (selected_cat && selected_cat !== frm.doc.claim_category) {
            frm.set_value('claim_category', selected_cat);
        }
    }).on('keydown', function(e) {
        if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault();
            $(this).click();
        }
    });
}


function toggle_per_diem_fields(frm) {
    const is_claimed = Boolean(frm.doc.is_per_diem_claimed);
    frm.toggle_display(['per_diem_days', 'claim_breakfast', 'claim_lunch', 'claim_dinner', 'per_diem_meals_note', 'per_diem_amount', 'per_diem_breakdown'], is_claimed);
    frm.toggle_enable(['per_diem_days', 'claim_breakfast', 'claim_lunch', 'claim_dinner', 'per_diem_meals_note', 'per_diem_breakdown'], is_claimed);
}

function toggle_category_sections(frm, should_scroll) {
    const cat = frm.doc.claim_category || 'General Expense';
    const is_client_travel = (cat === 'Client Visit Travel');
    const is_team_lunch = (cat === 'Team Lunch / Outing');
    const is_dinner = (cat === 'Dinner Allowance');
    const is_branch = (cat === 'Branch Expense & Maintenance');
    const is_general = (cat === 'General Expense');

    // 1. Client Visit Travel: Show Pre-Travel Authorization + Client Itinerary Table + Travel Summary
    frm.toggle_display('sb_pre_travel', is_client_travel);
    frm.toggle_display('sb_client_travel', is_client_travel);
    frm.toggle_display('sb_client_travel_summary', (is_client_travel || is_general));
    if (is_general) {
        // In General Expense, hide mileage-only fields and expand Food Per Diem column to full width
        frm.toggle_display(['cb_travel_summary_1', 'total_trip_distance_km', 'total_leg_mileage_amount', 'total_toll_parking_amount', 'travel_calculated_amount'], false);
        if (frm.fields_dict.total_trip_distance_km && frm.fields_dict.total_trip_distance_km.wrapper) {
            $(frm.fields_dict.total_trip_distance_km.wrapper).closest('.form-column').hide();
        }
        if (frm.fields_dict.claim_food_per_diem && frm.fields_dict.claim_food_per_diem.wrapper) {
            $(frm.fields_dict.claim_food_per_diem.wrapper).closest('.form-column').css({ 'flex': '0 0 100%', 'max-width': '100%' });
        }
    } else if (is_client_travel) {
        frm.toggle_display(['cb_travel_summary_1', 'total_trip_distance_km', 'total_leg_mileage_amount', 'total_toll_parking_amount', 'travel_calculated_amount'], true);
        if (frm.fields_dict.total_trip_distance_km && frm.fields_dict.total_trip_distance_km.wrapper) {
            $(frm.fields_dict.total_trip_distance_km.wrapper).closest('.form-column').show();
        }
        if (frm.fields_dict.claim_food_per_diem && frm.fields_dict.claim_food_per_diem.wrapper) {
            $(frm.fields_dict.claim_food_per_diem.wrapper).closest('.form-column').css({ 'flex': '', 'max-width': '' });
        }
    }

    // 2. Team Lunch / Outing: Show Participants Table & Team Details
    frm.toggle_display('sb_team_lunch', is_team_lunch);
    frm.toggle_display('sb_team_participants', is_team_lunch);

    // 3. Dinner Allowance: Show Dinner Gate
    frm.toggle_display('sb_dinner', is_dinner);

    // 4. Branch Expense: Show Branch Section
    frm.toggle_display('sb_branch_expense', is_branch);

    // 5. Expense Lines Table: Show for General Expense, Team Lunch, Branch, and Dinner (if lines present)
    frm.toggle_display('sb_lines', (is_general || is_team_lunch || is_branch || (is_dinner && frm.doc.expense_lines && frm.doc.expense_lines.length > 0)));

    // 6. Clean UI: Hide audit trail & voucher relationships on new/draft claims
    const show_audit = !frm.is_new() && !['Draft'].includes(frm.doc.status);
    frm.toggle_display('sb_audit', show_audit);
    frm.toggle_display('sb_fork', show_audit && (frm.doc.is_forked_voucher || frm.doc.parent_voucher));
    frm.toggle_display('sb_emp', true);
    frm.toggle_display('sb_bank', true);
    frm.toggle_display('sb_amounts', true);
}

function calculate_single_leg_mileage(frm, cdt, cdn) {
    const row = locals[cdt][cdn];
    const km = parseFloat(row.distance_km || 0.0);
    const mode = row.mode_of_travel || 'Two-Wheeler';
    const tier = row.city_tier || 'Metro Cities';

    let rate = 0.0;
    if (mode === 'Two-Wheeler') {
        rate = (tier === 'Metro Cities') ? 3.50 : 3.00;
    } else if (mode === 'Car') {
        rate = (tier === 'Metro Cities') ? 9.00 : 8.00;
    } else if (mode === 'Auto / Taxi') {
        rate = (tier === 'Metro Cities') ? 6.00 : 5.00;
    }

    const leg_mileage = Math.round(km * rate * 100) / 100;
    frappe.model.set_value(cdt, cdn, 'rate_per_km', rate);
    frappe.model.set_value(cdt, cdn, 'leg_amount', leg_mileage);

    update_multi_leg_travel_calculations(frm);
}

function recalculate_single_per_diem_row(frm, cdt, cdn) {
    let row = locals[cdt][cdn];
    let amt = 0.0;
    if (row.claim_breakfast) amt += 100.0;
    if (row.claim_lunch) amt += 200.0;
    if (row.claim_dinner) amt += 200.0;
    frappe.model.set_value(cdt, cdn, 'day_amount', amt);
    update_multi_leg_travel_calculations(frm);
}

function sync_per_diem_breakdown_rows(frm, num_days) {
    const target_days = parseInt(num_days || 1, 10);
    if (target_days <= 1) {
        if (frm.doc.per_diem_breakdown && frm.doc.per_diem_breakdown.length > 0) {
            frm.clear_table('per_diem_breakdown');
            frm.refresh_field('per_diem_breakdown');
        }
        return;
    }

    const existing = frm.doc.per_diem_breakdown || [];
    if (existing.length === target_days) {
        return;
    }

    if (existing.length > target_days) {
        // Shrink breakdown to target_days while keeping user edits on remaining rows
        frm.doc.per_diem_breakdown = existing.slice(0, target_days);
        frm.doc.per_diem_breakdown.forEach((r, idx) => { r.idx = idx + 1; });
        frm.refresh_field('per_diem_breakdown');
        return;
    }

    // Grow breakdown from existing.length up to target_days
    let start_date = frm.doc.posting_date || frappe.datetime.nowdate();
    if (existing.length > 0 && existing[existing.length - 1].travel_date) {
        let last = frappe.datetime.str_to_obj(existing[existing.length - 1].travel_date);
        last.setDate(last.getDate() + 1);
        start_date = frappe.datetime.obj_to_str(last);
    } else if (frm.doc.client_visit_legs && frm.doc.client_visit_legs.length > 0 && frm.doc.client_visit_legs[0].visit_date) {
        start_date = frm.doc.client_visit_legs[0].visit_date;
    }

    let cur = frappe.datetime.str_to_obj(start_date);
    for (let i = existing.length; i < target_days; i++) {
        let d_str = frappe.datetime.obj_to_str(cur);
        let row = frm.add_child('per_diem_breakdown');
        row.travel_date = d_str;
        if (existing.length === 0 && target_days > 1 && i === 0) {
            row.claim_breakfast = 0; row.claim_lunch = 1; row.claim_dinner = 1; row.remarks = 'Departure Day';
        } else if (target_days > 1 && i === target_days - 1) {
            row.claim_breakfast = 1; row.claim_lunch = 1; row.claim_dinner = 0; row.remarks = 'Return Day (Reach home before 7 PM)';
        } else {
            row.claim_breakfast = 1; row.claim_lunch = 1; row.claim_dinner = 1; row.remarks = 'Full Day Travel';
        }
        row.day_amount = (row.claim_breakfast ? 100 : 0) + (row.claim_lunch ? 200 : 0) + (row.claim_dinner ? 200 : 0);
        cur.setDate(cur.getDate() + 1);
    }
    frm.refresh_field('per_diem_breakdown');
}

function generate_per_diem_breakdown(frm, num_days) {
    if (!num_days || num_days <= 0) num_days = parseInt(frm.doc.per_diem_days || 1, 10);
    let start_date = frm.doc.posting_date || frappe.datetime.nowdate();
    if (frm.doc.client_visit_legs && frm.doc.client_visit_legs.length > 0) {
        let first_date = frm.doc.client_visit_legs[0].visit_date;
        if (first_date) start_date = first_date;
    }
    frm.clear_table('per_diem_breakdown');
    let cur = frappe.datetime.str_to_obj(start_date);
    for (let i = 0; i < num_days; i++) {
        let d_str = frappe.datetime.obj_to_str(cur);
        let row = frm.add_child('per_diem_breakdown');
        row.travel_date = d_str;
        if (num_days > 1 && i === 0) {
            row.claim_breakfast = 0; row.claim_lunch = 1; row.claim_dinner = 1; row.remarks = 'Departure Day';
        } else if (num_days > 1 && i === num_days - 1) {
            row.claim_breakfast = 1; row.claim_lunch = 1; row.claim_dinner = 0; row.remarks = 'Return Day (Reach home before 7 PM)';
        } else {
            row.claim_breakfast = 1; row.claim_lunch = 1; row.claim_dinner = 1; row.remarks = 'Full Day Travel';
        }
        row.day_amount = (row.claim_breakfast ? 100 : 0) + (row.claim_lunch ? 200 : 0) + (row.claim_dinner ? 200 : 0);
        cur.setDate(cur.getDate() + 1);
    }
    frm.refresh_field('per_diem_breakdown');
    update_multi_leg_travel_calculations(frm);
}

function generate_per_diem_breakdown_from_dates(frm, start_date, end_date) {
    if (!start_date) return;
    let num_days = 1;
    if (start_date && end_date) {
        let diff = frappe.datetime.get_diff(end_date, start_date) + 1;
        if (diff > 0) num_days = diff;
    }
    frm.set_value('per_diem_days', num_days);
    frm.clear_table('per_diem_breakdown');
    let cur = frappe.datetime.str_to_obj(start_date);
    for (let i = 0; i < num_days; i++) {
        let d_str = frappe.datetime.obj_to_str(cur);
        let row = frm.add_child('per_diem_breakdown');
        row.travel_date = d_str;
        if (num_days > 1 && i === 0) {
            row.claim_breakfast = 0; row.claim_lunch = 1; row.claim_dinner = 1; row.remarks = 'Departure Day';
        } else if (num_days > 1 && i === num_days - 1) {
            row.claim_breakfast = 1; row.claim_lunch = 1; row.claim_dinner = 0; row.remarks = 'Return Day (Reach home before 7 PM)';
        } else {
            row.claim_breakfast = 1; row.claim_lunch = 1; row.claim_dinner = 1; row.remarks = 'Full Day Travel';
        }
        row.day_amount = (row.claim_breakfast ? 100 : 0) + (row.claim_lunch ? 200 : 0) + (row.claim_dinner ? 200 : 0);
        cur.setDate(cur.getDate() + 1);
    }
    frm.refresh_field('per_diem_breakdown');
    update_multi_leg_travel_calculations(frm);
}

function generate_per_diem_breakdown_dialog(frm) {
    frappe.prompt([
        { fieldname: 'start_date', fieldtype: 'Date', label: __('Trip Departure Date'), reqd: 1, default: frappe.datetime.nowdate() },
        { fieldname: 'end_date', fieldtype: 'Date', label: __('Trip Return Date'), reqd: 1, default: frappe.datetime.nowdate() }
    ], function(values) {
        generate_per_diem_breakdown_from_dates(frm, values.start_date, values.end_date);
        frappe.show_alert({
            message: __('Generated day-wise meal schedule for trip.'),
            indicator: 'green'
        });
    }, __('📅 Build Daily Meal Schedule'), __('Generate Schedule'));
}

function show_pre_travel_approval_dialog(frm) {
    if (!frm.doc.pre_travel_request && !frm.doc.pre_approval_attachment) {
        frappe.msgprint(__('No Pre-Travel Authorization or Attachment is linked to this claim.'));
        return;
    }

    if (!frm.doc.pre_travel_request && frm.doc.pre_approval_attachment) {
        let file_url = frm.doc.pre_approval_attachment;
        let is_img = file_url.match(/\.(jpeg|jpg|gif|png|webp)$/i);
        let preview_html = is_img
            ? `<div style="text-align: center; padding: 15px;"><img src="${file_url}" style="max-width: 100%; max-height: 450px; border-radius: 8px; box-shadow: 0 2px 8px rgba(0,0,0,0.15);" /></div>`
            : `<div style="padding: 25px; text-align: center;"><p style="font-size: 14px; margin-bottom: 15px;">Uploaded Approval Document (${file_url.split('.').pop().toUpperCase()})</p><a href="${file_url}" target="_blank" class="btn btn-primary btn-sm"><i class="fa fa-download"></i> View / Download Pre-Approval Document</a></div>`;

        let d = new frappe.ui.Dialog({
            title: __('Pre-Travel Approval Document'),
            size: 'large',
            fields: [{ fieldtype: 'HTML', fieldname: 'preview_html', options: preview_html }]
        });
        d.show();
        return;
    }

    frappe.call({
        method: "ap_automation.ap_automation.doctype.employee_reimbursement_claim.employee_reimbursement_claim.get_pre_travel_details",
        args: { pre_travel_name: frm.doc.pre_travel_request },
        callback: function(r) {
            if (!r || !r.message) {
                frappe.msgprint(__('Unable to load Pre-Travel Request details.'));
                return;
            }
            let ptr = r.message;
            let visits = ptr.planned_client_visits || [];
            let visits_html = '';
            if (visits.length > 0) {
                visits_html = `
                    <div style="margin-top: 15px;">
                        <h6 style="font-weight: 700; color: #1e293b; margin-bottom: 8px;">📍 Planned Client Visits & Stops</h6>
                        <table class="table table-bordered table-sm" style="font-size: 12px; background: #fff;">
                            <thead style="background: #f1f5f9;">
                                <tr>
                                    <th>#</th>
                                    <th>Date</th>
                                    <th>Client / Company</th>
                                    <th>Route</th>
                                    <th>Purpose</th>
                                </tr>
                            </thead>
                            <tbody>
                                ${visits.map((v, i) => `
                                    <tr>
                                        <td>${i + 1}</td>
                                        <td>${v.visit_date || '-'}</td>
                                        <td><strong>${v.client_name || '-'}</strong> ${v.client_code ? `(${v.client_code})` : ''}</td>
                                        <td>${v.from_location || '-'} &rarr; ${v.to_location || '-'}</td>
                                        <td>${v.purpose || '-'}</td>
                                    </tr>
                                `).join('')}
                            </tbody>
                        </table>
                    </div>
                `;
            }

            let attachment_html = '';
            if (frm.doc.pre_approval_attachment) {
                let att = frm.doc.pre_approval_attachment;
                attachment_html = `
                    <div style="margin-top: 12px; padding: 10px; background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 6px;">
                        <strong>📎 Approval Attachment / Email:</strong>
                        <a href="${att}" target="_blank" style="margin-left: 8px; font-weight: 600; text-decoration: underline;">
                            Open Document <i class="fa fa-external-link"></i>
                        </a>
                    </div>
                `;
            }

            let budget_str = (ptr.estimated_budget || 0).toLocaleString('en-IN');
            let adv_str = (ptr.disbursed_advance_amount || 0).toLocaleString('en-IN');

            let content_html = `
                <div style="padding: 10px;">
                    <div class="row" style="margin-bottom: 12px;">
                        <div class="col-sm-6">
                            <span class="text-muted" style="font-size: 11px;">PRE-TRAVEL AUTHORIZATION ID</span><br>
                            <a href="/app/pre-travel-request/${ptr.name}" target="_blank" style="font-size: 15px; font-weight: 700; color: #2563eb;">
                                ${ptr.name} <i class="fa fa-external-link" style="font-size: 11px;"></i>
                            </a>
                        </div>
                        <div class="col-sm-6 text-right" style="text-align: right;">
                            <span class="badge badge-success" style="font-size: 12px; padding: 5px 10px; background-color: #10b981; color: white;">
                                ✓ ${ptr.status || 'Approved'}
                            </span>
                        </div>
                    </div>
                    <div style="background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; padding: 12px; margin-bottom: 12px;">
                        <div class="row">
                            <div class="col-sm-4">
                                <span class="text-muted" style="font-size: 11px;">EMPLOYEE</span><br>
                                <strong>${ptr.employee_name || ptr.employee}</strong>
                            </div>
                            <div class="col-sm-4">
                                <span class="text-muted" style="font-size: 11px;">DESTINATION</span><br>
                                <strong>${ptr.destination_city || 'Not specified'}</strong>
                            </div>
                            <div class="col-sm-4">
                                <span class="text-muted" style="font-size: 11px;">TRAVEL DATES</span><br>
                                <strong>${ptr.departure_date || '-'} &rarr; ${ptr.return_date || '-'}</strong>
                            </div>
                        </div>
                        <div class="row" style="margin-top: 10px;">
                            <div class="col-sm-4">
                                <span class="text-muted" style="font-size: 11px;">ESTIMATED BUDGET</span><br>
                                <strong>₹${budget_str}</strong>
                            </div>
                            <div class="col-sm-4">
                                <span class="text-muted" style="font-size: 11px;">DISBURSED ADVANCE</span><br>
                                <strong>₹${adv_str}</strong>
                            </div>
                            <div class="col-sm-4">
                                <span class="text-muted" style="font-size: 11px;">REPORTING MANAGER</span><br>
                                <strong>${ptr.reporting_manager_name || '-'}</strong>
                            </div>
                        </div>
                        <div style="margin-top: 10px;">
                            <span class="text-muted" style="font-size: 11px;">BUSINESS PURPOSE</span><br>
                            <p style="margin-bottom: 0; font-size: 12px;">${ptr.trip_purpose || '-'}</p>
                        </div>
                    </div>
                    ${visits_html}
                    ${attachment_html}
                </div>
            `;

            let d = new frappe.ui.Dialog({
                title: __('📋 Pre-Travel Authorization Quick-View'),
                size: 'large',
                fields: [{ fieldtype: 'HTML', fieldname: 'details_html', options: content_html }]
            });
            d.show();
        }
    });
}

function update_multi_leg_travel_calculations(frm) {
    const cat = frm.doc.claim_category;
    if (cat !== 'Client Visit Travel' && cat !== 'General Expense') return;

    let total_km = 0.0;
    let total_mileage = 0.0;
    let total_tolls = 0.0;

    if (cat === 'Client Visit Travel') {
        (frm.doc.client_visit_legs || []).forEach(row => {
            total_km += parseFloat(row.distance_km || 0.0);
            total_mileage += parseFloat(row.leg_amount || 0.0);
            total_tolls += parseFloat(row.toll_parking_amount || 0.0);
        });
    }

    let per_diem = 0.0;
    if (frm.doc.is_per_diem_claimed) {
        let breakdown = frm.doc.per_diem_breakdown || [];
        if (breakdown.length > 0) {
            breakdown.forEach(row => {
                let amt = (row.claim_breakfast ? 100 : 0) + (row.claim_lunch ? 200 : 0) + (row.claim_dinner ? 200 : 0);
                per_diem += amt;
            });
            if (frm.doc.per_diem_days !== breakdown.length) {
                frm.set_value('per_diem_days', breakdown.length);
            }
        } else {
            let daily_rate = 0.0;
            if (cint(frm.doc.claim_breakfast) === 1) daily_rate += 100.0;
            if (cint(frm.doc.claim_lunch) === 1) daily_rate += 200.0;
            if (cint(frm.doc.claim_dinner) === 1) daily_rate += 200.0;
            const days = parseInt(frm.doc.per_diem_days || 1, 10);
            per_diem = days * daily_rate;
        }
        if (Math.abs(parseFloat(frm.doc.per_diem_amount || 0.0) - per_diem) > 0.001) {
            frm.set_value('per_diem_amount', per_diem);
        }
    } else {
        if (parseFloat(frm.doc.per_diem_amount || 0.0) !== 0.0) {
            frm.set_value('per_diem_amount', 0.0);
        }
    }

    if (cat === 'Client Visit Travel') {
        const total_entitlement = Math.round((total_mileage + total_tolls + per_diem) * 100) / 100;
        const r_km = Math.round(total_km * 100) / 100;
        const r_mileage = Math.round(total_mileage * 100) / 100;
        const r_tolls = Math.round(total_tolls * 100) / 100;

        if (Math.abs(parseFloat(frm.doc.total_trip_distance_km || 0.0) - r_km) > 0.001) {
            frm.set_value('total_trip_distance_km', r_km);
        }
        if (Math.abs(parseFloat(frm.doc.total_leg_mileage_amount || 0.0) - r_mileage) > 0.001) {
            frm.set_value('total_leg_mileage_amount', r_mileage);
        }
        if (Math.abs(parseFloat(frm.doc.total_toll_parking_amount || 0.0) - r_tolls) > 0.001) {
            frm.set_value('total_toll_parking_amount', r_tolls);
        }
        if (Math.abs(parseFloat(frm.doc.travel_calculated_amount || 0.0) - total_entitlement) > 0.001) {
            frm.set_value('travel_calculated_amount', total_entitlement);
        }
    }

    frm.trigger('calculate_totals');
}

function update_team_lunch_calculations(frm) {
    if (frm.doc.claim_category !== 'Team Lunch / Outing') return;

    const participants = frm.doc.participants || [];
    let gross_cap = 0.0;
    let prior_claimed = 0.0;
    let total_available = 0.0;
    let latest_cap = 1250.0;

    participants.forEach(row => {
        const row_cap = parseFloat(row.quarterly_cap || 1250.0);
        latest_cap = row_cap;
        gross_cap += row_cap;
        prior_claimed += parseFloat(row.utilized_in_quarter || 0.0);
        total_available += parseFloat(row.available_balance || 0.0);
    });

    // Update dynamic per_head_cap and participant headcount cleanly
    if (Math.abs(parseFloat(frm.doc.per_head_cap || 0.0) - latest_cap) > 0.001) {
        frm.set_value('per_head_cap', latest_cap);
    }
    if (frm.doc.participant_count !== participants.length) {
        frm.set_value('participant_count', participants.length);
    }

    let bill_amount = 0.0;
    (frm.doc.expense_lines || []).forEach(row => {
        bill_amount += parseFloat(row.amount || 0.0);
    });

    const reimbursable = Math.min(bill_amount, total_available);

    const r_cap = Math.round(gross_cap * 100) / 100;
    const r_claimed = Math.round(prior_claimed * 100) / 100;
    const r_avail = Math.round(total_available * 100) / 100;
    const r_capped = Math.round(reimbursable * 100) / 100;

    if (frm.doc.participant_count !== participants.length) {
        frm.set_value('participant_count', participants.length);
    }
    if (Math.abs(parseFloat(frm.doc.total_team_entitlement || 0.0) - r_cap) > 0.001) {
        frm.set_value('total_team_entitlement', r_cap);
    }
    if (Math.abs(parseFloat(frm.doc.prior_quarter_claimed || 0.0) - r_claimed) > 0.001) {
        frm.set_value('prior_quarter_claimed', r_claimed);
    }
    if (Math.abs(parseFloat(frm.doc.remaining_quarter_budget || 0.0) - r_avail) > 0.001) {
        frm.set_value('remaining_quarter_budget', r_avail);
    }
    if (Math.abs(parseFloat(frm.doc.capped_claim_amount || 0.0) - r_capped) > 0.001) {
        frm.set_value('capped_claim_amount', r_capped);
    }

    if (reimbursable > 0 && total_available > 0) {
        const ratio = reimbursable / total_available;
        participants.forEach(row => {
            const avail = parseFloat(row.available_balance || 0.0);
            row.allocated_share = Math.round(avail * ratio * 100) / 100;
        });
        frm.refresh_field('participants');
    }

    frm.trigger('calculate_totals');
}

function refresh_all_participant_wallets(frm) {
    const participants = frm.doc.participants || [];
    if (participants.length === 0 || !frm.doc.activity_date) return;

    let pending = participants.filter(p => p.employee_id).length;
    if (pending === 0) return;

    participants.forEach((row) => {
        if (row.employee_id) {
            frappe.call({
                method: 'ap_automation.services.team_bonding_wallet_service.get_employee_team_lunch_wallet',
                args: {
                    employee_id: row.employee_id,
                    activity_date: frm.doc.activity_date
                },
                callback: function(r) {
                    if (r.message && r.message.status === 'SUCCESS') {
                        const data = r.message.data;
                        row.quarterly_cap = data.quarterly_cap;
                        row.utilized_in_quarter = data.utilized_in_quarter;
                        row.available_balance = data.available_balance;
                    }
                    pending--;
                    if (pending <= 0) {
                        frm.refresh_field('participants');
                        update_team_lunch_calculations(frm);
                    }
                }
            });
        }
    });
}

function apply_claim_flow_styles() {
    if (document.getElementById('ap-claim-flow-styles')) return;

    const css = `
        #ap-claim-header-mount, [data-fieldname="claim_visual_header_html"] {
            min-height: 175px;
            contain: layout style;
        }
        .ap-category-tabs-container {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
            gap: 12px;
            margin-top: 6px;
            margin-bottom: 16px;
            padding: 8px;
            background: #f8fafc;
            border: 1px solid #e2e8f0;
            border-radius: 12px;
        }
        .ap-category-tab-btn {
            display: flex;
            align-items: center;
            gap: 12px;
            padding: 12px 14px;
            background: #ffffff;
            border: 1.5px solid #e2e8f0;
            border-radius: 10px;
            cursor: pointer;
            transition: all 0.2s ease-in-out;
            box-shadow: 0 1px 2px rgba(0, 0, 0, 0.04);
            user-select: none;
        }
        .ap-category-tab-btn:hover {
            border-color: #3b82f6;
            transform: translateY(-2px);
            box-shadow: 0 4px 8px -1px rgba(59, 130, 246, 0.15);
        }
        .ap-category-tab-btn.tab-active {
            background: #eff6ff;
            border-color: #2563eb;
            box-shadow: 0 0 0 2px rgba(37, 99, 235, 0.25);
        }
        .tab-icon {
            font-size: 26px;
            display: flex;
            align-items: center;
            justify-content: center;
            min-width: 32px;
        }
        .tab-title {
            font-size: 13px;
            font-weight: 700;
            color: #1e293b;
        }
        .tab-active .tab-title {
            color: #1d4ed8;
        }
        .tab-desc {
            font-size: 11px;
            color: #64748b;
            margin-top: 2px;
            line-height: 1.2;
        }

        .ap-stepper-wrapper {
            background: #ffffff;
            border: 1px solid #e2e8f0;
            border-radius: 10px;
            padding: 12px 18px;
            margin-bottom: 18px;
            min-height: 70px;
            contain: layout;
        }
        .ap-stepper-trail {
            display: flex;
            justify-content: space-between;
            align-items: center;
            position: relative;
        }
        .ap-step-item {
            display: flex;
            flex-direction: column;
            align-items: center;
            flex: 1;
            position: relative;
            z-index: 1;
        }
        .ap-step-node {
            width: 28px;
            height: 28px;
            border-radius: 50%;
            display: flex;
            align-items: center;
            justify-content: center;
            font-size: 12px;
            font-weight: 700;
            background: #f1f5f9;
            color: #64748b;
            border: 2px solid #cbd5e1;
            margin-bottom: 6px;
        }
        .ap-step-label {
            font-size: 11px;
            font-weight: 600;
            color: #64748b;
            text-align: center;
        }
        .step-completed .ap-step-node {
            background: #10b981;
            border-color: #10b981;
            color: #ffffff;
        }
        .step-completed .ap-step-label {
            color: #047857;
        }
        .step-active .ap-step-node {
            background: #3b82f6;
            border-color: #2563eb;
            color: #ffffff;
            box-shadow: 0 0 0 4px rgba(59, 130, 246, 0.2);
        }
        .step-active .ap-step-label {
            color: #1d4ed8;
            font-weight: 700;
        }
        .step-rejected .ap-step-node {
            background: #ef4444;
            border-color: #dc2626;
            color: #ffffff;
        }
        .step-returned .ap-step-node {
            background: #f59e0b;
            border-color: #d97706;
            color: #ffffff;
        }

        [data-fieldname="client_visit_legs"] .grid-heading-row,
        [data-fieldname="participants"] .grid-heading-row {
            background-color: #f1f5f9;
            font-weight: 600;
        }
    `;

    const style = document.createElement('style');
    style.id = 'ap-claim-flow-styles';
    style.innerHTML = css;
    document.head.appendChild(style);
}

function setup_team_participants_query(frm) {
    if (!frm) return;
    const query_obj = function() {
        return {
            query: 'ap_automation.services.team_bonding_wallet_service.get_team_participants_query',
            filters: {
                company: (frm.doc && frm.doc.company) ? frm.doc.company : ''
            }
        };
    };
    frm.set_query('employee_id', 'participants', query_obj);
    if (frm.fields_dict && frm.fields_dict.participants && frm.fields_dict.participants.grid) {
        frm.fields_dict.participants.grid.get_field('employee_id').get_query = query_obj;
    }
}

frappe.ui.form.on('Employee Reimbursement Item', {
    invoice_number: function(frm, cdt, cdn) {
        const row = locals[cdt][cdn];
        if (!row || !row.invoice_number) return;
        frappe.call({
            method: 'ap_automation.ap_automation.doctype.employee_reimbursement_claim.employee_reimbursement_claim.check_duplicate_invoice_number',
            args: {
                invoice_number: row.invoice_number,
                current_claim: frm.is_new() ? null : frm.doc.name
            },
            callback: function(r) {
                if (r.message && r.message.duplicate) {
                    frappe.show_alert({ message: __(r.message.message), indicator: 'orange' }, 7);
                }
            }
        });
    }
});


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


frappe.ui.form.on('Employee Reimbursement Claim', {
    setup: function(frm) {
        frm.set_query('company', function() { return { query: 'ap_automation.services.company_access_service.get_all_ap_companies' }; });
        frm.set_query('company', 'expense_lines', function() { return { query: 'ap_automation.services.company_access_service.get_all_ap_companies' }; });
    }
});
