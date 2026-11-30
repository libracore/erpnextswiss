# -*- coding: utf-8 -*-
# Copyright (c) 2024-2026, libracore (https://www.libracore.com) and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document
from erpnextswiss.erpnextswiss.page.bank_wizard.bank_wizard import read_camt053_meta, read_camt053, make_payment_entry, get_default_accounts, apply_bank_wizard_patterns
from frappe import _
from frappe.utils import flt
import ast

class ebicsStatement(Document):
    def before_save(self):
        if self.status != "Completed":
            self.update_status_from_transactions()
        return
        
    def update_status_from_transactions(self):
        all_completed = True
        for t in self.transactions:
            if t.status != "Completed":
                all_completed = False
                break
        if all_completed:
            self.status = "Completed"
        return
        
    def parse_content(self, debug=False):
        """
        Read the xml content and parse into the doctype record
        """
        if not self.xml_content:
            frappe.throw( _("Cannot parse this file: {0}. No content found.").format(self.name) )
            
        # read meta data
        meta = read_camt053_meta(self.xml_content)
        self.update({
            'currency': meta.get('currency'),
            'opening_balance': meta.get('opening_balance'),
            'closing_balance': meta.get('closing_balance')
        })
        account_matches = frappe.db.sql("""
            SELECT `name`, `company`
            FROM `tabAccount`
            WHERE REPLACE(`iban`, " ", "") = %(iban)s AND `account_type` = "Bank";
            """, {'iban': (meta.get('iban') or "").replace(" ", "")}, as_dict=True)
        if debug:
            print("{0}".format(account_matches))
        if len(account_matches) > 0:
            self.account = account_matches[0]['name']
            self.company = account_matches[0]['company']
            self.transactions = []
            self.status = "Pending"             # reset status: transaction being added
            
            # read transactions (only if account is available) - note: transactions that are already recorded as payment entry are supressed
            transactions = read_camt053(self.xml_content, self.account)
            
            if debug:
                print("Txns: {0}".format(transactions))
            # read transactions into the child table
            for transaction in transactions.get('transactions'):
                if debug:
                    print("{0}".format(transaction))
                # verify that this unique ID has not already been imported (happens do to the licence block in fintech)
                duplicates = frappe.db.sql("""
                    SELECT `name`
                    FROM `tabebics Statement Transaction`
                    WHERE `unique_reference` = %(ref)s
                      AND `date` = %(date)s
                      AND `parent` != %(stmt)s;""",
                    {
                        'ref': transaction.get("unique_reference"),
                        'date': transaction.get("date"),
                        'stmt': self.name
                    },
                    as_dict=True
                )
                if len(duplicates) > 0:
                    continue                # skip, this transaction has 
                # stringify lists to store them in child table
                if transaction.get("invoice_matches"):
                    transaction['invoice_matches'] = "{0}".format(transaction.get("invoice_matches"))
                if transaction.get("expense_matches"):
                    transaction['expense_matches'] = "{0}".format(transaction.get("expense_matches"))
                
                transaction['status'] = "Pending"
                
                self.append("transactions", transaction)
                
        else:
            frappe.log_error( _("Unable to find matching account: please check your accounts and set IBAN {0}").format(meta.get('iban')), _("ebics statement parsing failed") )
        
        # save
        self.save()
        frappe.db.commit()
        
        return

    def process_transactions(self):
        """
        Analyse transactions and if possible, match them
        """
        default_accounts = get_default_accounts(company=self.company)
        default_customer = frappe.get_value("ERPNextSwiss Settings", "ERPNextSwiss Settings", "default_customer")
        default_supplier = frappe.get_value("ERPNextSwiss Settings", "ERPNextSwiss Settings", "default_supplier")
        
        for t in self.transactions:
            # if matched amount equals the transaction amount, create and submit payment
            if t.status == "Pending" and not t.payment_entry and t.matched_amount == t.amount and (t.party_match or t.employee_match):
                payment = {
                    'amount': t.amount,
                    'date': t.date,
                    'reference_no': t.unique_reference,
                    'party_iban': t.party_iban
                }
                if t.credit_debit == "DBIT":
                    # outflow: purchase invoice or expense
                    if t.invoice_matches:
                        payment.update({
                            'paid_from': self.account,
                            'paid_to': default_accounts.get('payable_account'),
                            'type': "Pay",
                            'party_type': "Supplier",
                            'party': t.party_match,
                            'references': t.invoice_matches,            # note: string will be parsed in make_payment_entry
                            'remarks': "{0}, {1}, {2}".format(t.transaction_reference or "", t.party_name or "", t.party_address or ""),
                            'auto_submit': 1,
                            'company': self.company
                        })
                    elif t.expense_matches:
                        payment.update({
                            'paid_from': self.account,
                            'paid_to': default_accounts.get('payable_account'),
                            'type': "Pay",
                            'party_type': "Employee",
                            'party': t.employee_match,
                            'references': t.expense_matches,            # note: string will be parsed in make_payment_entry
                            'remarks': "{0}, {1}, {2}".format(t.transaction_reference or "", t.party_name or "", t.party_address or ""),
                            'auto_submit': 1,
                            'company': self.company
                        })
                else:
                    # inflow: debtor
                    payment.update({
                        'paid_from': default_accounts.get('receivable_account'),
                        'paid_to': self.account,
                        'type': "Receive",
                        'party_type': "Customer",
                        'party': t.party_match,
                        'references': t.invoice_matches,            # note: string will be parsed in make_payment_entry
                        'remarks': "{0}, {1}, {2}".format(t.transaction_reference or "", t.party_name or "", t.party_address or ""),
                        'auto_submit': 1,
                        'company': self.company
                    })
                
                try:
                    payment = make_payment_entry(**payment)
                    t.payment_entry = payment.get('payment_entry')
                    t.status = "Completed"
                except Exception as err:
                    # keep status pending, so that it can be handled manually in the bank wizard
                    t.remarks = "{0}".format(err)
                    
            elif t.status == "Pending" and not t.payment_entry and t.pattern and flt(t.matched_amount) != flt(t.amount):
                # not fully matched, but a bank wizard pattern applies (same as the quick pattern button in the bank wizard)
                payment = {
                    'amount': t.amount,
                    'date': t.date,
                    'reference_no': t.unique_reference,
                    'party_iban': t.party_iban,
                    'references': t.invoice_matches,
                    'remarks': "{0}, {1}, {2}".format(t.transaction_reference or "", t.party_name or "", t.party_address or ""),
                    'auto_submit': 1,
                    'company': self.company,
                    'pattern': t.pattern
                }
                if t.credit_debit == "DBIT":
                    payment.update({
                        'paid_from': self.account,
                        'paid_to': default_accounts.get('payable_account'),
                        'type': "Pay",
                        'party_type': "Supplier",
                        'party': t.party_match or default_supplier
                    })
                else:
                    payment.update({
                        'paid_from': default_accounts.get('receivable_account'),
                        'paid_to': self.account,
                        'type': "Receive",
                        'party_type': "Customer",
                        'party': t.party_match or default_customer
                    })
                    
                if not payment.get('party'):
                    t.remarks = _("Pattern {0} matched, but no party found. Please set the default customer/supplier in the ERPNextSwiss Settings.").format(t.pattern)
                    continue
                    
                try:
                    payment = make_payment_entry(**payment)
                    t.payment_entry = payment.get('payment_entry')
                    t.status = "Completed"
                except Exception as err:
                    # keep status pending, so that it can be handled manually in the bank wizard
                    t.remarks = "{0}".format(err)
        
        # save
        self.save()
        frappe.db.commit()
        
        # run post-processing triggers
        self.post_process()
        
        return

    def post_process(self):
        """
        Use this hook to add post processing actions, i.e. custom matching
        
        Add in your custom hooks.py:
            doc_events = {
                "ebics Statement": {
                    "post_process": "myapp.mymodule.ebics.post_process_ebics"
                }
            }
        """
        events = frappe.get_hooks("doc_events")
        if events:
            ebics_events = events.get('ebics Statement')
            if ebics_events:
                post_processing_hooks = ebics_events.get('post_process')
                for hook in post_processing_hooks:
                    frappe.call(hook, self, "post_process")
                    
        return
