// Copyright (c) 2016-2026, libracore (https://www.libracore.com) and contributors
// For license information, please see license.txt
/* eslint-disable */
frappe.query_reports["Worktime Overview"] = {
    "filters": [
                {
                    "fieldname":"from_date",
                    "label": __("From date"),
                    "fieldtype": "Date",
                    "default": new Date().getFullYear() + "-01-01"
                },
                {
                    "fieldname":"to_date",
                    "label": __("To date"),
                    "fieldtype": "Date",
                    "default" : frappe.datetime.get_today()
                },
                {
                    "fieldname":"employee",
                    "label": __("Employee"),
                    "fieldtype": "Link",
                    "options": "Employee",
                    "hidden": frappe.user.has_role('HR Manager') ? 0 : 1,
                    "get_query": () => {
                        var company = frappe.query_report.get_filter_value('company');
                        return {
                            filters: frappe.user.has_role('HR Manager') ? {'company': company} : {}
                        }
                    },
                    "on_change": () => {
                        var report = frappe.query_report;
                        var employee = report.get_filter_value('employee');
                        if (frappe.user.has_role('HR Manager')) {
                            report.refresh();
                            return;
                        }
                        return frappe.call({
                            "method": "erpnextswiss.erpnextswiss.report.worktime_overview.worktime_overview.get_company",
                            "args": {"employee": employee},
                            "callback": function(response) {
                                if (report.get_filter_value('employee') === employee) {
                                    report.get_filter('company').set_input(response.message);
                                    report.refresh();
                                }
                            }
                        });
                    }
                },
                {
                    "fieldname":"company",
                    "label": __("Company"),
                    "fieldtype": "Link",
                    "options": "Company",
                    "reqd": 1,
                    "hidden": frappe.user.has_role('HR Manager') ? 0 : 1,
                    "on_change": () => {
                        frappe.query_report.set_filter_value('employee', "");
                        frappe.query_report.refresh();
                    }
                },
                {
                    "fieldname":"ignore_py",
                    "label": __("Ignore previous year"),
                    "fieldtype": "Check"
                }
            ],
    "onload": function() {
        return frappe.call({
            "method": "erpnextswiss.erpnextswiss.report.worktime_overview.worktime_overview.get_company",
            "args": {},
            "async": true,
            "callback": function(response) {
                var company = response.message;
                var company_filter = frappe.query_report.get_filter('company');
                company_filter.df.default = company;
                company_filter.refresh();
                company_filter.set_input(company_filter.df.default);
            }
        }).then(function() {
            if (frappe.user.has_role('HR Manager')) {
                return;
            }
            return frappe.call({
                "method": "erpnextswiss.erpnextswiss.report.worktime_overview.worktime_overview.can_select_employee",
                "callback": function(response) {
                    var employee_filter = frappe.query_report.get_filter('employee');
                    employee_filter.df.hidden = response.message ? 0 : 1;
                    employee_filter.refresh();
                }
            });
        });
    }
}
