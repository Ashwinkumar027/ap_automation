// Copyright (c) 2026, Quanti and contributors
// For license information, please see license.txt

frappe.ui.form.on('Pre Travel Request', {
    setup: function(frm) {
        // Enforce 4-Tier organizational employee query scoping
        frm.set_query('employee', function() {
            return {
                query: 'ap_automation.services.employee_reimbursement_permission_service.get_allowed_employee_query'
            };
        });
    },

    onload: function(frm) {
        apply_budget_and_status_visibility(frm);

        if (frm.is_new() && !frm.doc.employee) {
            frappe.call({
                method: "ap_automation.ap_automation.doctype.employee_reimbursement_claim.employee_reimbursement_claim.get_employee_claim_profile",
                args: { user_id: frappe.session.user },
                callback: function(r) {
                    if (r && r.message && r.message.name) {
                        frm.set_value('employee', r.message.name);
                    }
                }
            });
        }
    },

    refresh: function(frm) {
        if (frm.doc.docstatus === 0) {
            frm.enable_save();
            if (frm.page.btn_primary) {
                frm.page.btn_primary.show().removeClass('hide');
            }
        }
        $(frm.wrapper).off('dirty.ap_ptr_save_guard').on('dirty.ap_ptr_save_guard', function() {
            if (frm.doc.docstatus === 0 && frm.page && frm.page.btn_primary) {
                frm.enable_save();
                frm.page.btn_primary.show().removeClass('hide');
            }
        });
        apply_budget_and_status_visibility(frm);
        frm.set_df_property('status', 'read_only', 1);
        frm.set_df_property('advance_requested', 'hidden', 1);
        frm.set_df_property('disbursed_advance_amount', 'hidden', 1);
        frm.set_df_property('linked_claim', 'hidden', 1);

        const is_editable = frm.is_new() || !frm.doc.status || [
            'Draft', 'Returned for Correction', 'Returned to Employee', 'Rejected', 'Returned', 'Disputed'
        ].includes(frm.doc.status) || (frm.doc.status && frm.doc.status.startsWith('Returned'));
        frm.set_df_property('employee', 'read_only', !is_editable);
        frm.set_df_property('trip_purpose', 'read_only', !is_editable);
        frm.set_df_property('destination_city', 'read_only', !is_editable);
        frm.set_df_property('departure_date', 'read_only', !is_editable);
        frm.set_df_property('return_date', 'read_only', !is_editable);
        frm.set_df_property('estimated_budget', 'read_only', !is_editable);
        frm.set_df_property('planned_client_visits', 'read_only', !is_editable);

        frm.trigger('setup_ui_state');
        frm.trigger('render_action_buttons');
    },

    employee: function(frm) {
        if (frm.doc.employee) {
            frappe.call({
                method: "ap_automation.ap_automation.doctype.employee_reimbursement_claim.employee_reimbursement_claim.get_employee_claim_profile",
                args: { employee: frm.doc.employee },
                callback: function(r) {
                    if (r && r.message) {
                        let m = r.message;
                        if (m.employee_name) frm.set_value('employee_name', m.employee_name);
                        if (m.department) frm.set_value('department', m.department);
                        if (m.company) frm.set_value('company', m.company);
                        if (m.reports_to) {
                            frm.set_value('reporting_manager', m.reports_to);
                            frm.set_value('reporting_manager_name', m.reporting_manager_name || '');
                            frm.set_value('manager_user_id', m.manager_user_id || '');
                        } else {
                            frm.set_value('reporting_manager', '');
                            frm.set_value('reporting_manager_name', '');
                            frm.set_value('manager_user_id', '');
                        }
                    }
                }
            });
        }
    },

    setup_ui_state: function(frm) {
        const mgr_display = frm.doc.reporting_manager_name 
            ? `${frm.doc.reporting_manager_name} (${frm.doc.reporting_manager})` 
            : (frm.doc.reporting_manager || 'Reporting Manager');

        if (frm.doc.status === 'Approved') {
            frm.dashboard.set_headline_alert(
                __('<span class="indicator green">✅ Pre-Travel Request Approved by Reporting Manager. Ready to Link in Expense Claim.</span>')
            );
        } else if (frm.doc.status === 'Rejected') {
            frm.dashboard.set_headline_alert(
                __('<span class="indicator red">❌ Pre-Travel Request Rejected. Reason: {0}</span>', [frm.doc.rejection_reason || 'N/A'])
            );
        } else if (frm.doc.status === 'Pending Manager Approval') {
            frm.dashboard.set_headline_alert(
                __('<span class="indicator orange">⏳ Pending Approval from Reporting Manager: {0}</span>', [mgr_display])
            );
        } else if (frm.doc.status === 'Claim Linked') {
            frm.dashboard.set_headline_alert(
                __('<span class="indicator blue">🔗 Pre-Travel Request Linked to Expense Claim: {0}</span>', [frm.doc.linked_claim || ''])
            );
        }
    },

    render_action_buttons: function(frm) {
        if (frm.is_new()) return;

        const current_user = frappe.session.user;
        const is_owner = (frm.doc.owner === current_user);
        const is_system_mgr = frappe.user_roles.includes('System Manager') || frappe.user_roles.includes('Administrator') || current_user === 'Administrator';
        const is_manager = (frm.doc.manager_user_id === current_user) || is_system_mgr;

        // 1. Submit for Approval (Only for Owner / Employee in Draft / Returned)
        const is_editable_submit = [
            'Draft', 'Returned for Correction', 'Returned to Employee', 'Rejected', 'Returned', 'Disputed'
        ].includes(frm.doc.status) || (frm.doc.status && frm.doc.status.startsWith('Returned'));
        if (is_editable_submit && (is_owner || is_system_mgr)) {
            const btn_label = frm.doc.status === 'Draft' ? __('✈️ Submit Pre-Travel Request') : __('🚀 Resubmit Pre-Travel Request');
            frm.add_custom_button(btn_label, function() {
                frappe.confirm(
                    __('Submit Pre-Travel Request to your HRMS Reporting Manager?'),
                    function() {
                        frappe.call({
                            method: 'ap_automation.services.pre_travel_service.submit_pre_travel_request',
                            args: { docname: frm.doc.name },
                            freeze: true,
                            freeze_message: __('Routing to Reporting Manager...'),
                            callback: function(r) {
                                if (r.message && r.message.status === 'SUCCESS') {
                                    frappe.show_alert({ message: r.message.message, indicator: 'green' });
                                    frm.reload_doc();
                                }
                            }
                        });
                    }
                );
            }).addClass('btn-primary');
        }

        // 2. Approved: 1-Click Create Reimbursement Claim
        if (frm.doc.status === 'Approved' && !frm.doc.linked_claim) {
            frm.add_custom_button(__('Create Reimbursement Claim'), function() {
                frappe.new_doc('Employee Reimbursement Claim', {
                    claim_category: 'Client Visit Travel',
                    pre_travel_request: frm.doc.name,
                    employee: frm.doc.employee
                });
            }).addClass('btn-primary');
        }

        // 2. Manager Approval & Rejection Actions (STRICTLY for Reporting Manager / System Manager, NEVER claimant)
        if (frm.doc.status === 'Pending Manager Approval') {
            // If claimant employee is viewing, show waiting state and DO NOT show approve/reject buttons
            if (is_owner && !is_system_mgr && frm.doc.manager_user_id !== current_user) {
                return;
            }

            if (is_manager) {
                frm.add_custom_button(__('✅ Approve Request'), function() {
                    frappe.prompt([
                        {
                            fieldname: 'comments',
                            fieldtype: 'Small Text',
                            label: __('Approval Comments (Optional)')
                        }
                    ], function(values) {
                        frappe.call({
                            method: 'ap_automation.services.pre_travel_service.approve_pre_travel_request',
                            args: {
                                docname: frm.doc.name,
                                comments: values.comments
                            },
                            freeze: true,
                            freeze_message: __('Approving Pre-Travel Request...'),
                            callback: function(r) {
                                if (r.message && r.message.status === 'SUCCESS') {
                                    frappe.show_alert({ message: r.message.message, indicator: 'green' });
                                    frm.reload_doc();
                                }
                            }
                        });
                    }, __('Approve Pre-Travel Request'), __('Approve'));
                }).addClass('btn-success');

                frm.add_custom_button(__('❌ Reject Request'), function() {
                    frappe.prompt([
                        {
                            fieldname: 'reason',
                            fieldtype: 'Small Text',
                            label: __('Rejection Reason (Mandatory)'),
                            reqd: 1
                        }
                    ], function(values) {
                        frappe.call({
                            method: 'ap_automation.services.pre_travel_service.reject_pre_travel_request',
                            args: {
                                docname: frm.doc.name,
                                reason: values.reason
                            },
                            freeze: true,
                            freeze_message: __('Rejecting Pre-Travel Request...'),
                            callback: function(r) {
                                if (r.message && r.message.status === 'SUCCESS') {
                                    frappe.show_alert({ message: r.message.message, indicator: 'red' });
                                    frm.reload_doc();
                                }
                            }
                        });
                    }, __('Reject Pre-Travel Request'), __('Reject'));
                }).addClass('btn-danger');
            }
        }
    }
});

// Child Table Event Handlers for Pre Travel Client Visit
frappe.ui.form.on('Pre Travel Client Visit', {
    client_type: function(frm, cdt, cdn) {
        const row = locals[cdt][cdn];
        if (row.client_type === 'New Prospect / Lead') {
            frappe.model.set_value(cdt, cdn, 'client_code', '');
        }
    }
});

function apply_budget_and_status_visibility(frm) {
    frm.toggle_display('sb_budget', false);
    frm.toggle_display('estimated_budget', false);
    frm.toggle_reqd('estimated_budget', false);
    frm.toggle_display('status', false);
    frm.toggle_display('cb_status', false);
    frm.toggle_display('advance_requested', false);
    frm.toggle_display('disbursed_advance_amount', false);
    frm.toggle_display('linked_claim', false);

    frm.set_df_property('sb_budget', 'hidden', 1);
    frm.set_df_property('estimated_budget', 'hidden', 1);
    frm.set_df_property('estimated_budget', 'reqd', 0);
    frm.set_df_property('status', 'hidden', 1);
    frm.set_df_property('linked_claim', 'hidden', 1);

    if (frm.wrapper) {
        $(frm.wrapper).find('[data-fieldname="sb_budget"]').hide();
        $(frm.wrapper).find('[data-fieldname="estimated_budget"]').hide();
        $(frm.wrapper).find('[data-fieldname="status"]').hide();
        $(frm.wrapper).find('[data-fieldname="cb_status"]').hide();
        $(frm.wrapper).find('.section-head:contains("Estimated Travel Budget")').closest('.form-section').hide();
    }
}
