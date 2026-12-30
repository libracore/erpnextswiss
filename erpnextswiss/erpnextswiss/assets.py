# -*- coding: utf-8 -*-
# Copyright (c) 2018-2026, libracore (https://www.libracore.com) and contributors
# For license information, please see license.txt
import frappe

"""
This function allows to scrap an asset CH/AT-style, dated with yearly accumulated reconiliation
"""
@frappe.whitelist()
def smart_scrap(asset, date):
    if not frappe.has_permission(doctype="Asset", ptype="write", doc=asset):
        frappe.throw( _("Not permitted"), frappe.PermissionError)
        
    frappe.db.sql("""
        UPDATE `tabAsset`
        SET `disposal_date` = %(date)s, `status` = "Scrapped"
        WHERE `name` = %(asset)s""",
        {
            'asset': asset, 
            'date': date
        }
    )
    return
