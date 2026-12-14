# -*- coding: utf-8 -*-
# Copyright (c) 2026, libracore (https://www.libracore.com) and contributors
# For license information, please see license.txt
"""
    Allgemeine Schnittstelle zu Brevo v3.
    Die Regeln für einzelne Projekte liegen im jeweiligen Kunden-App.
"""

import frappe
import requests
from frappe.utils import cint
import time
from urllib.parse import quote
from uuid import UUID

class BrevoError(Exception):
    def __init__(self, message, status_code=None, ambiguous=False, code=None):
        super().__init__(message)
        self.status_code = status_code
        # Brevo kann die Mail schon angenommen haben, auch wenn die Antwort fehlt...
        self.ambiguous = ambiguous
        self.code = code


class BrevoAPI:
    BASE_URL = "https://api.brevo.com/v3"

    def __init__(self, api_key=None, timeout=20, session=None):
        if api_key is None:
            settings = frappe.get_doc("Brevo Settings")
            if not cint(settings.enabled):
                raise BrevoError("Brevo ist nicht aktiviert.")
            
            api_key = settings.get_password("api_key")
            timeout = settings.request_timeout or timeout
        
        if not api_key:
            raise BrevoError("Der Brevo API-Key fehlt.")
        
        self.timeout = max(1, min(int(timeout), 120))
        self.session = session or requests.Session()
        self.headers = {"api-key": api_key, "accept": "application/json"}

    def _request(self, method, path, payload=None, params=None, retry=True):
        """
            Kontaktanfragen werden bei Fehlern wiederholt, aber Mails werden nicht automatisch erneut gesendet
        """
        attempts = 3 if retry else 1
        for attempt in range(attempts):
            try:
                response = self.session.request(
                    method, self.BASE_URL + path, headers=self.headers,
                    json=payload, params=params, timeout=self.timeout,
                )
            except requests.RequestException:
                if attempt + 1 < attempts:
                    time.sleep(2 ** attempt)
                    continue

                # Error-Log ohne(!) Zugangsdaten, Anfragedaten und Empfängeradressen
                raise BrevoError("Brevo-Verbindung fehlgeschlagen.", ambiguous=not retry)
            
            if response.status_code == 429 or response.status_code >= 500:
                if attempt + 1 < attempts:
                    try:
                        delay = float(response.headers.get("Retry-After", 2 ** attempt))
                    except (TypeError, ValueError):
                        delay = 2 ** attempt
                    time.sleep(max(0, min(delay, 30)))
                    continue
            
            if not 200 <= response.status_code < 300:
                try:
                    body = response.json()
                    code = body.get("code") if isinstance(body, dict) else None
                except ValueError:
                    code = None
                
                # Nur bekannte Fehlercodes werden übernehmen, die Antworttexte könnten persönliche Daten enthalten...
                if code not in {"invalid_parameter", "missing_parameter", "out_of_range", "unauthorized",
                                "permission_denied", "document_not_found", "not_enough_credits",
                                "duplicate_parameter", "duplicate_request", "account_under_validation"}:
                    code = None
                
                raise BrevoError(
                    "Brevo HTTP {0}{1}.".format(response.status_code, " ({0})".format(code) if code else ""),
                    status_code=response.status_code,
                    code=code,
                    ambiguous=not retry and (response.status_code >= 500 or
                              response.status_code in (408, 409, 425) or
                              code in ("duplicate_parameter", "duplicate_request")),
                )
            
            if response.status_code == 204 or not response.content:
                return {}
            try:
                return response.json()
            except ValueError:
                raise BrevoError("Ungültige Brevo-Antwort.", ambiguous=not retry)

    def test_connection(self):
        self._request("GET", "/account")
        return {"success": True}

    def get_attributes(self):
        return self._request("GET", "/contacts/attributes")["attributes"]

    def get_contact(self, identifier):
        try:
            return self._request("GET", "/contacts/" + quote(str(identifier), safe=""))
        except BrevoError as error:
            if error.status_code == 404:
                return None
            raise

    def upsert_contact(self, email, attributes=None, list_ids=None):
        payload = {"email": email, "attributes": attributes or {}, "updateEnabled": True}
        if list_ids is not None:
            payload["listIds"] = [int(value) for value in list_ids]
        
        # emailBlacklisted, smsBlacklisted und forceMerge werden nicht mitgesendet
        return self._request("POST", "/contacts", payload)

    def update_contact(self, identifier, attributes=None, list_ids=None, unlink_list_ids=None):
        payload = {"attributes": attributes or {}}
        if list_ids is not None:
            payload["listIds"] = [int(value) for value in list_ids]
        
        if unlink_list_ids is not None:
            payload["unlinkListIds"] = [int(value) for value in unlink_list_ids]
        
        return self._request("PUT", "/contacts/" + quote(str(identifier), safe=""), payload)

    def get_list_contacts(self, list_id):
        offset = 0
        while True:
            page = self._request("GET", "/contacts/lists/{0}/contacts".format(int(list_id)), params={"limit": 500, "offset": offset})
            contacts = page.get("contacts", [])

            for contact in contacts:
                yield contact
            
            offset += len(contacts)
            if not contacts or offset >= page.get("count", offset):
                break

    def _change_list(self, list_id, emails, action):
        if not emails:
            return {}
        
        result = self._request("POST", "/contacts/lists/{0}/contacts/{1}".format(int(list_id), action), {"emails": list(emails)})

        # Auch bei erfolgreichem HTTP-Status könnten einzelne Listenänderungen gescheitert sein
        if result.get("failure") or (result.get("contacts") or {}).get("failure"):
            raise BrevoError("Brevo hat nicht alle Listenänderungen übernommen.")
        
        return result

    def add_contacts_to_list(self, list_id, emails):
        return self._change_list(list_id, emails, "add")

    def remove_contacts_from_list(self, list_id, emails):
        return self._change_list(list_id, emails, "remove")

    def send_transactional_email(self, to, template_id, params=None, sender=None, reply_to=None, attachments=None, idempotency_key=None):
        payload = {"to": to, "templateId": int(template_id), "params": params or {}}

        for key, value in (("sender", sender), ("replyTo", reply_to), ("attachment", attachments)):
            if value is not None:
                payload[key] = value
        
        if idempotency_key:
            payload["headers"] = {"IdempotencyKey": str(UUID(str(idempotency_key)))}
        
        result = self._request("POST", "/smtp/email", payload, retry=False)

        if not result.get("messageId"):
            raise BrevoError("Brevo hat keine messageId geliefert.", ambiguous=True)
        
        return result


@frappe.whitelist()
def test_connection():
    frappe.only_for("System Manager")
    return BrevoAPI().test_connection()
