// AP Automation — Live Master Auto-Sync Helper (Employee / Supplier / Bank Account)
// Automatically pulls fresh Master details into open Draft/Unsaved AP forms on tab focus
// or via "↻ Refresh Master Details" without reloading the page or losing unsaved rows.

(function() {
    const SYNC_DOCTYPES = [
        'Employee Reimbursement Claim',
        'Pre Travel Request',
        'Petty Cash Entry',
        'Event Advance Request',
        'Vendor Invoice Claim',
        'Admin Weekly Vendor Claim',
        'AP Purchase Order'
    ];

    const EDITABLE_STATUSES = new Set([
        '', 'Draft', 'Not Saved', 'Rejected', 'Disputed', 'Pending Employee Resubmission'
    ]);

    function is_editable_draft(frm) {
        if (!frm || !frm.doc) return false;
        if (cint(frm.doc.docstatus) !== 0) return false;
        const st = (frm.doc.status || '').trim();
        return EDITABLE_STATUSES.has(st) || st.startsWith('Returned');
    }

    function apply_if_changed(frm, fieldname, val) {
        if (!val || !frm.fields_dict[fieldname]) return false;
        if ((frm.doc[fieldname] || '') !== val) {
            frm.doc[fieldname] = val;
            frm.refresh_field(fieldname);
            return true;
        }
        return false;
    }

    function sync_form_masters(frm, silent) {
        if (!is_editable_draft(frm)) return;
        const dt = frm.doctype;

        const args = { doctype: dt };
        if (frm.doc.employee) args.employee = frm.doc.employee;
        if (frm.doc.custodian) args.custodian = frm.doc.custodian;
        if (frm.doc.spoc) args.spoc = frm.doc.spoc;
        if (frm.doc.vendor) args.vendor = frm.doc.vendor;

        const child_vendors = [];
        if (dt === 'Vendor Invoice Claim') {
            (frm.doc.items || []).forEach(r => { if (r.vendor) child_vendors.push(r.vendor); });
        } else if (dt === 'Admin Weekly Vendor Claim') {
            (frm.doc.vendor_lines || []).forEach(r => { if (r.vendor) child_vendors.push(r.vendor); });
        }
        if (child_vendors.length > 0) {
            args.vendors = JSON.stringify(child_vendors);
        }

        if (!args.employee && !args.custodian && !args.spoc && !args.vendor && !args.vendors) {
            return;
        }

        frappe.call({
            method: 'ap_automation.services.master_sync_service.refresh_live_master_details',
            args: args,
            quiet: !!silent,
            callback: function(r) {
                if (!r.message) return;
                let updated = false;
                const emp = r.message.employee || {};
                const vend = r.message.vendor || {};
                const vmap = r.message.vendors || {};

                // Employee-based DocTypes
                if (emp.employee) {
                    if (dt === 'Employee Reimbursement Claim') {
                        updated |= apply_if_changed(frm, 'employee_name', emp.employee_name);
                        updated |= apply_if_changed(frm, 'company', emp.company);
                        updated |= apply_if_changed(frm, 'department', emp.department);
                        updated |= apply_if_changed(frm, 'bank_name', emp.bank_name);
                        updated |= apply_if_changed(frm, 'bank_account_number', emp.bank_account_number);
                        updated |= apply_if_changed(frm, 'bank_ifsc_code', emp.bank_ifsc_code);
                        updated |= apply_if_changed(frm, 'reporting_manager', emp.reporting_manager);
                        updated |= apply_if_changed(frm, 'manager_user_id', emp.manager_user_id);
                    } else if (dt === 'Pre Travel Request') {
                        updated |= apply_if_changed(frm, 'employee_name', emp.employee_name);
                        updated |= apply_if_changed(frm, 'company', emp.company);
                        updated |= apply_if_changed(frm, 'department', emp.department);
                        updated |= apply_if_changed(frm, 'reporting_manager', emp.reporting_manager);
                        updated |= apply_if_changed(frm, 'reporting_manager_name', emp.reporting_manager_name);
                        updated |= apply_if_changed(frm, 'manager_user_id', emp.manager_user_id);
                    } else if (dt === 'Petty Cash Entry') {
                        updated |= apply_if_changed(frm, 'bank_name', emp.bank_name);
                        updated |= apply_if_changed(frm, 'custodian_bank_account', emp.bank_account_number);
                        updated |= apply_if_changed(frm, 'custodian_ifsc_code', emp.bank_ifsc_code);
                    } else if (dt === 'Event Advance Request') {
                        updated |= apply_if_changed(frm, 'spoc_name', emp.employee_name);
                        updated |= apply_if_changed(frm, 'bank_name', emp.bank_name);
                        updated |= apply_if_changed(frm, 'bank_account_number', emp.bank_account_number);
                        updated |= apply_if_changed(frm, 'bank_ifsc_code', emp.bank_ifsc_code);
                    }
                }

                // Vendor Header
                if (vend.vendor) {
                    if (dt === 'Vendor Invoice Claim') {
                        updated |= apply_if_changed(frm, 'vendor_name', vend.vendor_name);
                        updated |= apply_if_changed(frm, 'vendor_gstin', vend.vendor_gstin);
                        updated |= apply_if_changed(frm, 'bank_name', vend.bank_name);
                        updated |= apply_if_changed(frm, 'bank_account_number', vend.bank_account_number);
                        updated |= apply_if_changed(frm, 'bank_ifsc_code', vend.bank_ifsc_code);
                    } else if (dt === 'AP Purchase Order') {
                        updated |= apply_if_changed(frm, 'vendor_name', vend.vendor_name);
                        updated |= apply_if_changed(frm, 'vendor_gstin', vend.vendor_gstin);
                        if (!frm.doc.vendor_email && vend.vendor_email) {
                            updated |= apply_if_changed(frm, 'vendor_email', vend.vendor_email);
                        }
                        if (!frm.doc.vendor_mobile && vend.vendor_mobile) {
                            updated |= apply_if_changed(frm, 'vendor_mobile', vend.vendor_mobile);
                        }
                    }
                }

                // Vendor Child Tables
                if (dt === 'Vendor Invoice Claim' && Object.keys(vmap).length > 0) {
                    let grid_changed = false;
                    (frm.doc.items || []).forEach(row => {
                        const info = vmap[row.vendor];
                        if (!info) return;
                        ['vendor_name', 'vendor_gstin', 'bank_beneficiary_name', 'bank_account_number', 'bank_ifsc_code', 'penny_drop_status'].forEach(k => {
                            if (info[k] && (row[k] || '') !== info[k]) {
                                row[k] = info[k];
                                grid_changed = true;
                            }
                        });
                    });
                    if (grid_changed) {
                        frm.refresh_field('items');
                        updated = true;
                    }
                }

                if (dt === 'Admin Weekly Vendor Claim' && Object.keys(vmap).length > 0) {
                    let grid_changed = false;
                    (frm.doc.vendor_lines || []).forEach(row => {
                        const info = vmap[row.vendor];
                        if (!info) return;
                        ['vendor_name', 'bank_beneficiary_name', 'bank_account_number', 'bank_ifsc_code', 'penny_drop_status'].forEach(k => {
                            if (info[k] && (row[k] || '') !== info[k]) {
                                row[k] = info[k];
                                grid_changed = true;
                            }
                        });
                    });
                    if (grid_changed) {
                        frm.refresh_field('vendor_lines');
                        updated = true;
                    }
                }

                if (updated) {
                    frappe.show_alert({
                        message: __('Synced latest Master details (Employee / Supplier / Bank) automatically.'),
                        indicator: 'green'
                    }, 4);
                } else if (!silent) {
                    frappe.show_alert({
                        message: __('Master details are already up to date.'),
                        indicator: 'blue'
                    }, 3);
                }
            }
        });
    }

    // Bind window focus listener once globally with 3-second debounce
    let _last_focus_sync = 0;
    window.addEventListener('focus', function() {
        const now = Date.now();
        if (now - _last_focus_sync < 3000) return;
        const frm = window.cur_frm;
        if (!frm || !SYNC_DOCTYPES.includes(frm.doctype)) return;
        if (!is_editable_draft(frm)) return;
        _last_focus_sync = now;
        sync_form_masters(frm, true);
    });

    SYNC_DOCTYPES.forEach(dt => {
        frappe.ui.form.on(dt, {
            refresh: function(frm) {
                if (is_editable_draft(frm)) {
                    frm.add_custom_button(__('↻ Refresh Master Details'), function() {
                        sync_form_masters(frm, false);
                    }, __('Actions'));
                }
            }
        });
    });
})();
