import frappe
from frappe.model.document import Document
from frappe.utils import cint


class BrevoSettings(Document):
    def validate(self):
        if not 1 <= cint(self.request_timeout) <= 120:
            frappe.throw("Der Brevo-Timeout muss zwischen 1 und 120 Sekunden liegen.")
        if cint(self.enabled) and not self.get_password("api_key", raise_exception=False):
            frappe.throw("Bitte einen Brevo API-Key hinterlegen.")
