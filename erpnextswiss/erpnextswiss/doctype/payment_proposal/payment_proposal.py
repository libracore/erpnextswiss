# -*- coding: utf-8 -*-
# Copyright (c) 2018-2026, libracore (https://www.libracore.com) and contributors
# For license information, please see license.txt

from __future__ import unicode_literals
import frappe
from frappe.model.document import Document
from frappe import _
from datetime import datetime, timedelta
import time
from erpnextswiss.erpnextswiss.common_functions import get_building_number, get_street_name, get_pincode, get_city, get_primary_address, split_address_to_street_and_building
from erpnextswiss.erpnextswiss.xml import validate_xml_against_xsd
import html          # used to escape xml content
from frappe.utils import cint, flt, get_url_to_form, rounded, getdate
from unidecode import unidecode     # used to remove German/French-type special characters from bank identifieres
import os
import re
import unicodedata

PAYMENT_REMARKS = "From Payment Proposal {0}"

XML_SCHEMA_FILES = {
    'CH': {
        '03':     "apps/erpnextswiss/erpnextswiss/public/xsd/pain.001.001.03.xsd",
        '05':     "apps/erpnextswiss/erpnextswiss/public/xsd/pain.001.001.05.xsd",
        '03CH02': "apps/erpnextswiss/erpnextswiss/public/xsd/pain.001.001.03.ch.02.xsd",
        '09':     "apps/erpnextswiss/erpnextswiss/public/xsd/pain.001.001.09.xsd",
        '09CH03': "apps/erpnextswiss/erpnextswiss/public/xsd/pain.001.001.09.ch.03.xsd"
    },
    'AT': {
        '03':     "apps/erpnextswiss/erpnextswiss/public/xsd/pain.001.001.03.xsd",
        '05':     "apps/erpnextswiss/erpnextswiss/public/xsd/pain.001.001.05.xsd",
        '03CH02': "apps/erpnextswiss/erpnextswiss/public/xsd/pain.001.001.03.ch.02.xsd",
        '09':     "apps/erpnextswiss/erpnextswiss/public/xsd/pain.001.001.09.xsd",
        '09CH03': "apps/erpnextswiss/erpnextswiss/public/xsd/pain.001.001.09.ch.03.xsd"
    }
}

ALLOWED_CHARS = re.compile(r"[A-Za-z0-9+|?/\-:().,']")

# Characters that don't decompose via NFKD
TRANSLIT_CHARS = str.maketrans({
    "ä": "ae", "ö": "oe", "ü": "ue",
    "Ä": "Ae", "Ö": "Oe", "Ü": "Ue",
    "ß": "ss", "æ": "ae", "Æ": "AE", "œ": "oe", "Œ": "OE",
    "ø": "o", "Ø": "O", "đ": "d", "Đ": "D", "ł": "l", "Ł": "L",
    "’": "'", "‘": "'", "–": "-", "—": "-", "_": "-",
    "&": "+",
})

class PaymentProposal(Document):
    def validate(self):
        document_errors = []
        # check company settigs
        company_address = get_primary_address(target_name=self.company, target_type="Company")
        if (not company_address
            or not company_address.address_line1
            or not company_address.pincode
            or not company_address.city):
                document_errors.append( _("Company address missing or incomplete.") )
        # closing on the intermediate account with skonto deduction requires a skonto account
        if cint(self.use_intermediate) == 1 and (not self.skonto_account or not self.skonto_cost_center):
            if any(skonto_applies(purchase_invoice) for purchase_invoice in self.purchase_invoices):
                document_errors.append( _("Please provide a skonto account and cost center.") )
        if self.pay_from_account:
            payment_account = frappe.get_doc('Account', self.pay_from_account)
            if not payment_account.iban:
                document_errors.append( _("IBAN missing in pay from account.") )
        # perform some checks to improve file quality/stability
        for purchase_invoice in self.purchase_invoices: 
            pinv = frappe.get_doc("Purchase Invoice", purchase_invoice.purchase_invoice)
            # check addresses (mandatory in ISO 20022
            if not pinv.supplier_address:
                document_errors.append( _("Address missing for purchase invoice <a href=\"/desk#Form/Purchase Invoice/{0}\">{0}</a>").format(pinv.name) )
            # check target account info
            if purchase_invoice.payment_type == "ESR":
                if not purchase_invoice.esr_reference or not purchase_invoice.esr_participation_number:
                    document_errors.append( _("ESR: missing transaction information (participant number or reference) in <a href=\"/desk#Form/Purchase Invoice/{0}\">{0}</a>").format(pinv.name) )
            else:
                supl = frappe.get_doc("Supplier", pinv.supplier)
                if not supl.iban:
                    document_errors.append( _("Missing IBAN for purchase invoice <a href=\"/desk#Form/Purchase Invoice/{0}\">{0}</a>").format(pinv.name) )
        # check expense records
        for expense_claim in self.expenses:
            emp = frappe.get_doc("Employee", expense_claim.employee)
            if not emp.bank_ac_no:
                document_errors.append( _("Employee <a href=\"/desk#Form/Employee/{0}\">{0}</a> has no bank account number.").format(emp.name) )
        if document_errors:
            frappe.throw( _("The following data issues prevent the creation of a valid payment proposal") + ":<br><table class='table'><tr><td>" + "</td></tr><tr><td>".join(document_errors) + "</td></tr></table>" );
        return
        
    def on_submit(self):
        if (len(self.purchase_invoices) + len(self.expenses) + len(self.salaries)) == 0:
            frappe.throw( _("No transactions found. You can remove this entry.") )
        # clean payments (to prevent accumulation on re-submit)
        self.payments = []
        # create the aggregated payment table
        # collect customers
        suppliers = []
        total = 0
        for purchase_invoice in self.purchase_invoices:
            if purchase_invoice.supplier not in suppliers:
                suppliers.append(purchase_invoice.supplier)
        # aggregate purchase invoices
        for supplier in suppliers:
            amount = 0
            references = []
            currency = ""
            address = ""
            payment_type = "SEPA"
            # try executing in 90 days (will be reduced by actual due dates)
            exec_date = datetime.strptime(self.date, "%Y-%m-%d") + timedelta(days=90)
            for purchase_invoice in self.purchase_invoices:
                if purchase_invoice.supplier == supplier:
                    currency = purchase_invoice.currency
                    pinv = frappe.get_doc("Purchase Invoice", purchase_invoice.purchase_invoice)
                    address = pinv.supplier_address
                    references.append(purchase_invoice.external_reference)
                    # find if skonto applies
                    if purchase_invoice.skonto_date:
                        skonto_date = datetime.strptime(purchase_invoice.skonto_date, "%Y-%m-%d")
                    due_date = datetime.strptime(purchase_invoice.due_date, "%Y-%m-%d")
                    if (purchase_invoice.skonto_date) and (skonto_date.date() >= datetime.now().date()):  
                        this_amount = purchase_invoice.skonto_amount    
                        line_date = skonto_date
                    else:
                        this_amount = purchase_invoice.amount
                        line_date = due_date
                    if exec_date.date() > line_date.date():
                        exec_date = line_date
                    payment_type = purchase_invoice.payment_type
                    if payment_type == "ESR" or self.individual_payments == 1:
                        # run as individual payment (not aggregated)
                        supl = frappe.get_doc("Supplier", supplier)
                        addr = frappe.get_doc("Address", address)
                        self.add_payment(
                            receiver_name=supl.supplier_name, 
                            iban=supl.iban, 
                            payment_type=payment_type,
                            address_line1=addr.address_line1, 
                            address_line2="{0} {1}".format(addr.pincode, addr.city), 
                            country=addr.country,
                            pincode=addr.pincode,
                            city=addr.city,
                            amount=this_amount, 
                            currency=currency, 
                            reference=purchase_invoice.external_reference, 
                            execution_date=line_date, 
                            esr_reference=purchase_invoice.esr_reference, 
                            esr_participation_number=purchase_invoice.esr_participation_number, 
                            bic=supl.bic,
                            receiver_id=supl.name
                        )
                        total += this_amount
                    else:
                        amount += this_amount
                    # mark sales invoices as proposed
                    invoice = frappe.get_doc("Purchase Invoice", purchase_invoice.purchase_invoice)
                    invoice.is_proposed = 1
                    invoice.save()
                    # create payment on intermediate: on the date of the invoice line (due or skonto date),
                    # but not before the date of the payment proposal (past due dates would end up in past periods)
                    if self.use_intermediate == 1:
                        
                        self.create_payment("Supplier", supplier, 
                            "Purchase Invoice", purchase_invoice.purchase_invoice, max(line_date.date(), getdate(self.date)),
                            this_amount, self.company, outstanding_amount=purchase_invoice.amount)
            # make sure execution date is valid
            if exec_date < datetime.now():
                exec_date = datetime.now()      # + timedelta(days=1)
            # add new payment record
            if amount > 0:
                supl = frappe.get_doc("Supplier", supplier)
                addr = frappe.get_doc("Address", address)
                if payment_type == "ESR":           # prevent if last invoice was by ESR, but others are also present -> pay as IBAN
                    payment_type = "IBAN"
                self.add_payment(
                    receiver_name=supl.supplier_name, 
                    iban=supl.iban, 
                    payment_type=payment_type,
                    address_line1=addr.address_line1, 
                    address_line2="{0} {1}".format(addr.pincode, addr.city), 
                    country=addr.country, 
                    pincode=addr.pincode, 
                    city=addr.city,
                    amount=amount, 
                    currency=currency, 
                    reference=" ".join(references), 
                    execution_date=exec_date, 
                    bic=supl.bic, 
                    receiver_id=supl.name
                )
                total += amount
        # collect employees
        employees = []
        account_currency = frappe.get_value("Account", self.pay_from_account, 'account_currency')
        for expense_claim in self.expenses:
            if expense_claim.employee not in employees:
                employees.append(expense_claim.employee)
        # aggregate expense claims
        for employee in employees:
            amount = 0
            references = []
            currency = ""
            for expense_claim in self.expenses:
                if expense_claim.employee == employee:
                    amount += expense_claim.amount
                    currency = account_currency
                    references.append(expense_claim.expense_claim)
                    # mark expense claim as proposed
                    invoice = frappe.get_doc("Expense Claim", expense_claim.expense_claim)
                    invoice.is_proposed = 1
                    invoice.save()
                    # create payment on intermediate
                    if cint(self.use_intermediate) == 1:
                        self.create_payment("Employee", employee, 
                            "Expense Claim", expense_claim.expense_claim, self.date,
                            expense_claim.amount, self.company)
            # add new payment record
            emp = frappe.get_doc("Employee", employee)
            if not emp.permanent_address:
                frappe.throw( _("Employee <a href=\"/desk#Form/Employee/{0}\">{0}</a> has no address.").format(emp.name) )
            address_lines = (emp.permanent_address or "").split("\n")
            plz_city = address_lines[1].split(" ")
            cntry = get_country_from_iban(emp.bank_ac_no, frappe.get_value("Company", emp.company, "country"))
            self.add_payment(
                receiver_name=emp.employee_name, 
                iban=emp.bank_ac_no,
                bic=emp.bic or '',
                payment_type="IBAN",
                address_line1=address_lines[0],
                address_line2=address_lines[1],
                country=cntry,
                pincode=plz_city[0],
                city=plz_city[1],
                amount=amount,
                currency=currency,
                reference=" ".join(references),
                execution_date=self.date
            )
            total += amount
        # add salaries
        for salary in self.salaries:
            # mark expense claim as proposed
            salary_slip = frappe.get_doc("Salary Slip", salary.salary_slip)
            salary_slip.is_proposed = 1
            salary_slip.save()
            # create payment on intermediate: on the target date, but not before the date of the payment proposal
            if self.use_intermediate == 1:
                self.create_payment("Employee", salary.employee, 
                    "Salary Slip", salary.salary_slip, max(getdate(salary.target_date or self.date), getdate(self.date)),
                    salary.amount, self.company)
            # add new payment record
            emp = frappe.get_doc("Employee", salary.employee)
            if not emp.permanent_address:
                frappe.throw( _("Employee <a href=\"/desk#Form/Employee/{0}\">{0}</a> has no address.").format(emp.name) )
            address_lines = emp.permanent_address.split("\n")
            plz_city = address_lines[1].split(" ")
            cntry = get_country_from_iban(emp.bank_ac_no, frappe.get_value("Company", emp.company, "country"))
            self.add_payment(
                receiver_name=emp.employee_name, 
                iban=emp.bank_ac_no,
                bic=emp.bic or '',
                payment_type="IBAN",
                address_line1=address_lines[0],
                address_line2=address_lines[1],
                country=cntry,
                pincode=plz_city[0],
                city=plz_city[1],
                amount=salary.amount,
                currency=account_currency,
                reference=(unidecode(salary.salary_slip))[-35:],
                execution_date=salary.target_date,
                is_salary=1
            )
            total += salary.amount
        # update total
        self.total = total
        # save
        self.save()

    def on_cancel(self):
        # reset is_proposed
        for purchase_invoice in self.purchase_invoices:
            # un-mark sales invoices as proposed
            invoice = frappe.get_doc("Purchase Invoice", purchase_invoice.purchase_invoice)
            invoice.is_proposed = 0
            invoice.save()        
        for expense_claim in self.expenses:
            # un-mark expense claim as proposed
            invoice = frappe.get_doc("Expense Claim", expense_claim.expense_claim)
            invoice.is_proposed = 0
            invoice.save()   
        for salary_slip in self.salaries:
            # un-mark salary slip as proposed
            invoice = frappe.get_doc("Salary Slip", salary_slip.salary_slip)
            invoice.is_proposed = 0
            invoice.save()
            
        if cint(self.use_intermediate) == 1:
            # cancel payment entries
            payments = frappe.get_all("Payment Entry", 
                filters={'payment_type': "Pay",
                    'paid_from': self.intermediate_account,
                    'remarks': PAYMENT_REMARKS.format(self.name),
                    'docstatus': 1},
                fields=['name']
            )
            for p in payments:
                doc = frappe.get_doc("Payment Entry", p['name'])
                doc.cancel()
                
        return
    
    def add_payment(self, receiver_name, iban, payment_type, address_line1, 
        address_line2, country, pincode, city, amount, currency, reference, execution_date, 
        esr_reference=None, esr_participation_number=None, bic=None, is_salary=0,
        receiver_id=None):
            # prepare payment date
            if isinstance(execution_date,datetime):
                pay_date = execution_date
            else:
                pay_date = datetime.strptime(execution_date, "%Y-%m-%d")
            # assure that payment date is not in th past
            if pay_date.date() < datetime.now().date():
                pay_date = datetime.now().date()
            # append payment record
            new_payment = self.append('payments', {
                'receiver': receiver_name,
                'receiver_id': receiver_id,
                'iban': iban,
                'bic': bic,
                'payment_type': payment_type,
                'receiver_address_line1': address_line1,
                'receiver_address_line2': address_line2,
                'receiver_pincode': pincode,
                'receiver_city': city,
                'receiver_country': country,    
                'amount': amount,
                'currency': currency,
                'reference': "{0}...".format(reference[:136]) if len(reference) > 140 else reference,
                'execution_date': pay_date,
                'esr_reference': esr_reference,
                'esr_participation_number': esr_participation_number,
                'is_salary': is_salary 
            })
            return
    
    def create_payment(self, party_type, party_name, 
                            reference_type, reference_name, date,
                            amount, company, outstanding_amount=None):
        """
        Pay a document from the intermediate account
        
        amount: the amount paid by the bank (with skonto deduction)
        outstanding_amount: the amount that closes the document (default: amount); a difference is
            booked as skonto deduction
        """
        if outstanding_amount is None:
            outstanding_amount = amount
        intermediate_currency = frappe.get_cached_value("Account", self.intermediate_account, 'account_currency')
        # amounts: paid from the intermediate account (paid_amount), received on the party account and
        # allocated to the document (received_amount, outstanding_amount: party account currency)
        received_amount = amount
        exchange_rate = 1           # party account currency -> intermediate (company) currency
        if reference_type == "Purchase Invoice":
            credit_to = frappe.get_value(reference_type, reference_name, "credit_to")
            # if the document is in a foreign currency, calculate to expected value
            if frappe.get_value(reference_type, reference_name, "currency") != intermediate_currency:
                conversion_rate = frappe.get_value(reference_type, reference_name, "conversion_rate")
                if frappe.get_cached_value("Account", credit_to, "account_currency") == intermediate_currency:
                    # party account in the intermediate currency: pay and close in that currency
                    amount = received_amount = rounded(amount * conversion_rate, 2)
                    outstanding_amount = rounded(outstanding_amount * conversion_rate, 2)
                else:
                    # party account in the document currency: pay the converted amount, close in the document currency
                    exchange_rate = conversion_rate
                    amount = rounded(received_amount * conversion_rate, 2)
        elif reference_type == "Expense Claim":
            credit_to = frappe.get_value(reference_type, reference_name, "payable_account")
        elif reference_type == "Salary Slip":
            credit_to = frappe.get_value("Company", 
                frappe.get_value(reference_type, reference_name, "company"), "default_payroll_payable_account")
        else:
            frappe.throw( _("Payments on the intermediate account are not supported for {0}").format(reference_type) )
        # create new payment entry
        new_payment_entry = frappe.get_doc({
            'doctype': 'Payment Entry',
            'company': company, 
            'payment_type': "Pay",
            'party_type': party_type,
            'party': party_name,
            'posting_date': date,
            'paid_from': self.intermediate_account,
            'paid_to': credit_to,
            'received_amount': received_amount,
            'paid_amount': amount,
            'source_exchange_rate': 1,
            'target_exchange_rate': exchange_rate,
            'reference_no': reference_name,
            'reference_date': date,
            'remarks': PAYMENT_REMARKS.format(self.name)
        })
        if reference_type != "Salary Slip":
            # a salary slip cannot be referenced in a payment entry: the payment is booked against the
            # employee on the payroll payable account and reconciled with the payroll journal entry
            new_payment_entry.append('references', { 
                'reference_doctype': reference_type,
                'reference_name': reference_name,
                'allocated_amount': outstanding_amount,
                'due_date': date,
                'total_amount': outstanding_amount,
                'outstanding_amount': outstanding_amount
            })
            if flt(outstanding_amount - received_amount, 2):
                # skonto: the document is closed with its full amount, the deduction reduces the expense
                if not self.skonto_account or not self.skonto_cost_center:
                    frappe.throw( _("Please provide a skonto account and cost center.") )
                new_payment_entry.append('deductions', {
                    'account': self.skonto_account,
                    'cost_center': self.skonto_cost_center,
                    # in company currency
                    'amount': flt(amount - rounded(outstanding_amount * exchange_rate, 2), 2)
                })
        inserted_payment_entry = new_payment_entry.insert()
        inserted_payment_entry.submit()
        frappe.db.commit()
        return inserted_payment_entry
        
    @frappe.whitelist()
    def create_bank_file(self):
        data = {}
        settings = frappe.get_doc("ERPNextSwiss Settings", "ERPNextSwiss Settings")
        data['xml_version'] = settings.get("xml_version")
        data['xml_region'] = settings.get("banking_region")
        data['msgid'] = "MSG-" + time.strftime("%Y%m%d%H%M%S")                # message ID (unique, SWIFT-characters only)
        data['date'] = time.strftime("%Y-%m-%dT%H:%M:%S")                    # creation date and time ( e.g. 2010-02-15T07:30:00 )
        # number of transactions in the file
        transaction_count = 0
        # total amount of all transactions ( e.g. 15850.00 )  (sum of all amounts)
        control_sum = 0.0
        # define company address
        data['company'] = {
            'name': html.escape(self.company)
        }
        company_address = get_primary_address(target_name=self.company, target_type="Company")
        if company_address:
            # crop lines if required (length limitation), then escape
            address_line1 = (company_address.address_line1 or "")[:35]
            data['company']['address_line1'] = html.escape(address_line1)
            data['company']['address_line2'] = html.escape("{0} {1}".format(company_address.pincode, company_address.city)[:35])
            data['company']['country_code'] = company_address['country_code']
            data['company']['street'] = html.escape(get_street_name(address_line1)[:35])
            data['company']['building'] = html.escape(get_building_number(address_line1)[:5])
            data['company']['pincode'] = html.escape((company_address.pincode or "")[:16])
            data['company']['city'] = html.escape((company_address.city or "")[:35])
        ### Payment Information (PmtInf, B-Level)
        # payment information records (1 .. 99'999)
        payment_account = frappe.get_doc('Account', self.pay_from_account)
        if not payment_account.iban or not payment_account.bic:
            frappe.throw( _("Account {0} is missing IBAN and/or BIC".format(
                self.pay_from_account) ) )
        data['company']['iban'] = "{0}".format(payment_account.iban.replace(" ", ""))
        data['company']['bic'] = "{0}".format(payment_account.bic.replace(" ", ""))
        data['payments'] = []
        # batch booking shows a file as one sum on the bank statement; individual booking lists each payment
        # with creditor and end-to-end ID, so it can be matched to its invoice (salaries stay batch booked)
        individual_booking = cint(settings.get("individual_supplier_payment_booking"))
        for payment in self.payments:
            # end-to-end identification (should be used and unique within B-level; payment entry name)
            end_to_end_id = clean_str(payment.reference, 35)
            payment_content = ""
            payment_record = {
                'id': "PMTINF-{0}-{1}".format(self.name, transaction_count),   # unique (in this file) identification for the payment ( e.g. PMTINF-01, PMTINF-PE-00005 )
                'method': "TRF",             # payment method (TRF or TRA, no impact in Switzerland)
                'batch': "false" if individual_booking and not payment.is_salary else "true",   # batch booking (true or false)
                'required_execution_date': getdate(payment.execution_date).strftime("%Y-%m-%d"),         # Requested Execution Date (e.g. 2010-02-22, remove time element)
                'debtor': {                    # debitor (technically ignored, but recommended)  
                    'name': html.escape(self.company),
                    'account': "{0}".format(payment_account.iban.replace(" ", "")),
                    'bic': "{0}".format(payment_account.bic)
                },
                'instruction_id': "INSTRID-{0}-{1}".format(self.name, transaction_count),          # instruction identification
                'end_to_end_id': end_to_end_id,
                'currency': payment.currency,
                'amount': round(payment.amount, 2),
                'creditor': {
                    'name': html.escape(payment.receiver[:70] if payment.payment_type == "SEPA" else payment.receiver[:140]),     # SEPA: max. 70 characters
                    'address_line1': html.escape(payment.receiver_address_line1[:35]),
                    'address_line2': html.escape(payment.receiver_address_line2[:35]),
                    'street': html.escape(get_street_name(payment.receiver_address_line1)[:35]),
                    'building': html.escape(get_building_number(payment.receiver_address_line1)[:5]),
                    'country_code': frappe.get_value("Country", payment.receiver_country, "code").upper(),
                    'pincode': html.escape((payment.receiver_pincode or "")[:16]),
                    'city': html.escape((payment.receiver_city or "")[:35])
                },
                'is_salary': payment.is_salary
            }
            if payment.payment_type == "SEPA":
                # service level code (e.g. SEPA)
                payment_record['service_level'] = "SEPA"
                payment_record['iban'] = payment.iban.replace(" ", "")
                payment_record['reference'] = payment.reference
            elif payment.payment_type == "ESR":
                # Decision whether ESR or QRR
                if 'CH' in payment.esr_participation_number:
                    # It is a QRR
                    payment_record['service_level'] = "QRR"                    # only internal information
                    payment_record['esr_participation_number'] = payment.esr_participation_number.replace(" ", "")                    # handle esr_participation_number as QR-IBAN
                    payment_record['esr_reference'] = payment.esr_reference.replace(" ", "")                    # handle esr_reference as QR-Reference
                else:
                    # proprietary (nothing or CH01 for ESR)            
                    payment_record['local_instrument'] = "CH01"
                    payment_record['service_level'] = "ESR"                    # only internal information
                    payment_record['esr_participation_number'] = payment.esr_participation_number
                    payment_record['esr_reference'] = payment.esr_reference.replace(" ", "")
            else:
                payment_record['service_level'] = "IBAN"
                payment_record['iban'] = payment.iban.replace(" ", "")
                payment_record['reference'] = payment.reference
                payment_record['bic'] = (payment.bic or "").replace(" ", "")
            # once the payment is extracted for payment, submit the record
            transaction_count += 1
            control_sum += round(payment.amount, 2)
            data['payments'].append(payment_record)
        data['transaction_count'] = transaction_count
        data['control_sum'] = control_sum
        
        # render file
        single_payment = cint(self.get("single_payment"))
        if data['xml_version'] == "09" and not single_payment:
            content = frappe.render_template('erpnextswiss/erpnextswiss/doctype/payment_proposal/pain-001-001-09.html', data)
        elif data['xml_version'] == "09" and single_payment:
            content = frappe.render_template('erpnextswiss/erpnextswiss/doctype/payment_proposal/pain-001-001-09_single_payment.html', data)
        elif single_payment:
            content = frappe.render_template('erpnextswiss/erpnextswiss/doctype/payment_proposal/pain-001_single_payment.html', data)
        else:
            content = frappe.render_template('erpnextswiss/erpnextswiss/doctype/payment_proposal/pain-001.html', data)
        
        # apply unidecode if enabled
        if cint(settings.get("use_unidecode")) == 1:
            content = unidecode(content)
        
        # validate xml
        if cint(settings.get("validate_xml")) == 1:
            xml_schema = os.path.join(frappe.utils.get_bench_path(), XML_SCHEMA_FILES[settings.get("banking_region")][settings.get("xml_version")])
            validated, errors = validate_xml_against_xsd(content, xml_schema)
            if not validated:
                frappe.log_error("{0}\n\n{1}".format(errors, content), "XML validation failed (pain.001)")
                frappe.throw("Validation error: {0}".format(errors))
        
        return { 'content': content }
    
    @frappe.whitelist()
    def create_wise_file(self):
        data = {
            'payments': []
        }
        source_currency = frappe.get_cached_value("Account", self.pay_from_account, "account_currency")
        for payment in self.payments:
            data['payments'].append({
                'recipient': payment.receiver,
                'recipient_mail': "",
                'reference': payment.reference,
                'amount': rounded(payment.amount, 2),
                'source_currency': source_currency,
                'target_currency': payment.currency,
                'iban': payment.iban.replace(" ", "")
            })

        # render file
        content = frappe.render_template('erpnextswiss/erpnextswiss/doctype/payment_proposal/transferwise_payments.html', data)
        return { 'content': content }
        
    def add_creditor_info(self, payment):
        payment_content = ""
        # creditor information
        payment_content += make_line("        <Cdtr>") 
        # name of the creditor/supplier
        payment_content += make_line("          <Nm>" + html.escape(payment.receiver)  + "</Nm>")
        # address of creditor/supplier (should contain at least country and first address line
        payment_content += make_line("          <PstlAdr>")
        # street name
        payment_content += make_line("            <StrtNm>{0}</StrtNm>".format(html.escape(get_street_name(payment.receiver_address_line1))))
        # building number
        payment_content += make_line("            <BldgNb>{0}</BldgNb>".format(html.escape(get_building_number(payment.receiver_address_line1))))
        # postal code
        payment_content += make_line("            <PstCd>{0}</PstCd>".format(html.escape(get_pincode(payment.receiver_address_line2))))
        # town name
        payment_content += make_line("            <TwnNm>{0}</TwnNm>".format(html.escape(get_city(payment.receiver_address_line2))))
        country = frappe.get_doc("Country", payment.receiver_country)
        payment_content += make_line("            <Ctry>" + country.code.upper() + "</Ctry>")
        payment_content += make_line("          </PstlAdr>")
        payment_content += make_line("        </Cdtr>") 
        return payment_content
        
    @frappe.whitelist()
    def has_active_ebics_connection(self):
        """
        Find an activated ebics connection for this payment proposal:
        prefer the connection that already delivered statements for the pay from account,
        otherwise fall back to an activated connection of the company
        """
        statements = frappe.db.sql("""
            SELECT `tabebics Statement`.`ebics_connection`
            FROM `tabebics Statement`
            JOIN `tabebics Connection` ON `tabebics Connection`.`name` = `tabebics Statement`.`ebics_connection`
            WHERE `tabebics Statement`.`account` = %(account)s
              AND `tabebics Connection`.`activated` = 1
            ORDER BY `tabebics Statement`.`creation` DESC
            LIMIT 1;
            """, {'account': self.pay_from_account}, as_dict=True)
        if len(statements) > 0:
            return statements[0]['ebics_connection']
        
        connections = frappe.get_all("ebics Connection", 
            filters={'company': self.company, 'activated': 1},
            fields=['name'],
            order_by='creation ASC'
        )
        if len(connections) > 0:
            return connections[0]['name']
        return 0
        
# this function will create a new payment proposal
@frappe.whitelist()
def create_payment_proposal(date=None, company=None, currency=None):
    if not date:
        # get planning days
        planning_days = int(frappe.get_value("ERPNextSwiss Settings", "ERPNextSwiss Settings", 'planning_days'))
        date = datetime.now() + timedelta(days=planning_days) 
        if not planning_days:
            frappe.throw( _("Please configure the planning period in ERPNextSwiss Settings.") )
    # check companies (take first created if none specififed)
    if company == None:
        companies = frappe.get_all("Company", filters={}, fields=['name'], order_by='creation')
        company = companies[0]['name']
    # get all suppliers with open purchase invoices
    sql_query = ("""SELECT 
                  `tabPurchase Invoice`.`supplier` AS `supplier`, 
                  `tabPurchase Invoice`.`name` AS `name`,
                  /* if creditor currency = document currency, use outstanding amount, otherwise grand total (in currency) */
                  (IF (`tabPurchase Invoice`.`currency` = `tabAccount`.`account_currency`,
                   `tabPurchase Invoice`.`outstanding_amount`,
                   `tabPurchase Invoice`.`grand_total`
                   )) AS `outstanding_amount`,
                  `tabPurchase Invoice`.`due_date` AS `due_date`, 
                  `tabPurchase Invoice`.`currency` AS `currency`,
                  `tabPurchase Invoice`.`bill_no` AS `external_reference`,
                  (IF (IFNULL(`tabPayment Terms Template`.`skonto_days`, 0) = 0, 
                     `tabPurchase Invoice`.`due_date`, 
                     (DATE_ADD(`tabPurchase Invoice`.`posting_date`, INTERVAL `tabPayment Terms Template`.`skonto_days` DAY))
                     )) AS `skonto_date`,
                  /* if creditor currency = document currency, use outstanding amount, otherwise grand total (in currency) */
                  (IF (`tabPurchase Invoice`.`currency` = `tabAccount`.`account_currency`,
                    (((100 - IFNULL(`tabPayment Terms Template`.`skonto_percent`, 0))/100) * `tabPurchase Invoice`.`outstanding_amount`),
                    (((100 - IFNULL(`tabPayment Terms Template`.`skonto_percent`, 0))/100) * `tabPurchase Invoice`.`grand_total`)
                    )) AS `skonto_amount`,
                  `tabPurchase Invoice`.`payment_type` AS `payment_type`,
                  `tabPurchase Invoice`.`esr_reference_number` AS `esr_reference`,
                  `tabSupplier`.`esr_participation_number` AS `esr_participation_number`,
                  `tabPurchase Invoice`.`currency` AS `currency`
                FROM `tabPurchase Invoice` 
                LEFT JOIN `tabPayment Terms Template` ON `tabPurchase Invoice`.`payment_terms_template` = `tabPayment Terms Template`.`name`
                LEFT JOIN `tabSupplier` ON `tabPurchase Invoice`.`supplier` = `tabSupplier`.`name`
                LEFT JOIN `tabAccount` ON `tabAccount`.`name` = `tabPurchase Invoice`.`credit_to`
                WHERE `tabPurchase Invoice`.`docstatus` = 1 
                  AND `tabPurchase Invoice`.`outstanding_amount` > 0
                  AND ((`tabPurchase Invoice`.`due_date` <= '{date}') 
                    OR ((IF (IFNULL(`tabPayment Terms Template`.`skonto_days`, 0) = 0, `tabPurchase Invoice`.`due_date`, (DATE_ADD(`tabPurchase Invoice`.`posting_date`, INTERVAL `tabPayment Terms Template`.`skonto_days` DAY)))) <= '{date}'))
                  AND `tabPurchase Invoice`.`is_proposed` = 0
                  AND `tabPurchase Invoice`.`company` = '{company}'
                GROUP BY `tabPurchase Invoice`.`name`;""".format(date=date, company=company))
    purchase_invoices = frappe.db.sql(sql_query, as_dict=True)
    # get all purchase invoices that pending
    total = 0.0
    invoices = []
    for invoice in purchase_invoices:
        if not currency or invoice.currency == currency:
            reference = invoice.external_reference or invoice.name
            new_invoice = { 
                'supplier': invoice.supplier,
                'purchase_invoice': invoice.name,
                'amount': invoice.outstanding_amount,
                'due_date': invoice.due_date,
                'currency': invoice.currency,
                'skonto_date': invoice.skonto_date,
                'skonto_amount': invoice.skonto_amount,
                'payment_type': invoice.payment_type,
                'esr_reference': invoice.esr_reference,
                'esr_participation_number': invoice.esr_participation_number,
                'external_reference': unidecode(reference)
            }
            total += invoice.skonto_amount
            invoices.append(new_invoice)
    # get all open expense claims
    sql_query = ("""SELECT `name`, 
                  `employee`, 
                  `total_sanctioned_amount` AS `amount`,
                  `payable_account` 
                FROM `tabExpense Claim`
                WHERE `docstatus` = 1 
                  AND `status` = "Unpaid" 
                  AND `is_proposed` = 0
                  AND `company` = '{company}';""".format(company=company))
    expense_claims = frappe.db.sql(sql_query, as_dict=True)          
    expenses = []
    if not currency or currency == frappe.get_cached_value("Company", company, "default_currency"):
        for expense in expense_claims:
            new_expense = { 
                'expense_claim': expense.name,
                'employee': expense.employee,
                'amount': expense.amount,
                'payable_account': expense.payable_account
            }
            total += expense.amount
            expenses.append(new_expense)
    # get all open salary slips
    salaries = []
    if cint(frappe.get_value("ERPNextSwiss Settings", "ERPNextSwiss Settings", "enable_salary_payment")) == 1:
        sql_query = ("""SELECT `tabSalary Slip`.`name`, 
                      `tabSalary Slip`.`employee`, 
                      `tabSalary Slip`.`net_pay` AS `amount`,
                      `tabCompany`.`default_payroll_payable_account` AS `payable_account`,
                      `tabSalary Slip`.`posting_date` AS `posting_date`
                    FROM `tabSalary Slip`
                    LEFT JOIN `tabCompany` ON `tabSalary Slip`.`company` = `tabCompany`.`name`
                    WHERE `tabSalary Slip`.`docstatus` = 1 
                      AND `tabSalary Slip`.`is_proposed` = 0
                      AND `tabSalary Slip`.`net_pay` > 0
                      AND `tabSalary Slip`.`company` = '{company}';""".format(company=company))
        salary_slips = frappe.db.sql(sql_query, as_dict=True)          
        # append salary slips
        if not currency or currency == frappe.get_cached_value("Company", company, "default_currency"):
            for salary_slip in salary_slips:
                new_salary = { 
                    'salary_slip': salary_slip.name,
                    'employee': salary_slip.employee,
                    'amount': salary_slip.amount,
                    'payable_account': salary_slip.payable_account,
                    'target_date': salary_slip.posting_date
                }
                total += salary_slip.amount
                salaries.append(new_salary)
    # create new record
    new_record = None
    now = datetime.now()
    date = now + timedelta(days=1)
    new_proposal = frappe.get_doc({
        'doctype': "Payment Proposal",
        'title': "{year:04d}-{month:02d}-{day:02d}".format(year=now.year, month=now.month, day=now.day),
        'date': "{year:04d}-{month:02d}-{day:02d}".format(year=date.year, month=date.month, day=date.day),
        'purchase_invoices': invoices,
        'expenses': expenses,
        'salaries': salaries,
        'company': company,
        'total': total
    })
    proposal_record = new_proposal.insert(ignore_permissions=True)      # ignore permissions, as noone has create permission to prevent the new button
    new_record = proposal_record.name
    frappe.db.commit()
    return get_url_to_form("Payment Proposal", new_record)

# adds Windows-compatible line endings (to make the xml look nice)    
def make_line(line):
    return line + "\r\n"

# get the country of an account from its IBAN (e.g. DE for German employees), fallback to default
def get_country_from_iban(iban, default_country):
    country_code = (iban or "").replace(" ", "")[:2].lower()
    return frappe.get_value("Country", {'code': country_code}, "name") or default_country


"""
Allow to release purchase invoices (switch to next revision, before that exists, so it can be cancelled)
"""
@frappe.whitelist()
def release_from_payment_proposal(purchase_invoice):
    pinv = frappe.get_doc("Purchase Invoice", purchase_invoice)
    if pinv.amended_from:
        parts = pinv.name.split("-")
        new_name = "{0}-{1}".format("-".join(parts[:-1]), (cint(parts[-1]) + 1))
    else:
        new_name = "{0}-1".format(pinv.name)
    frappe.db.sql("""UPDATE `tabPayment Proposal Purchase Invoice` 
        SET `purchase_invoice` = "{new_name}" 
        WHERE `purchase_invoice` = "{old_name}";""".format(new_name=new_name, old_name=pinv.name))
    frappe.db.commit()
    return

def skonto_applies(purchase_invoice):
    """True if the payment proposal pays this invoice with skonto deduction (skonto date not passed)"""
    return bool(purchase_invoice.skonto_date) \
        and getdate(purchase_invoice.skonto_date) >= datetime.now().date() \
        and flt(purchase_invoice.skonto_amount, 2) < flt(purchase_invoice.amount, 2)

def clean_str(s: str, max_len: int = 35) -> str:
    s = s.translate(TRANSLIT_CHARS)
    # é -> e, ñ -> n, ... (decompose, then drop combining marks)
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    out = []
    for c in s:
        if ALLOWED_CHARS.fullmatch(c):
            out.append(c)
        # everything else is dropped
    return s.strip()[:max_len].rstrip()