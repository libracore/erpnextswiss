# Copyright (c) 2023-2024, libracore and Contributors
# License: GNU General Public License v3. See license.txt
#
#
# This module fetches public holidays from the OpenHolidays API.
#
#  API base:      https://openholidaysapi.org
#  Documentation: https://openholidaysapi.org/swagger/index.html
#
# Execute manually from
#
#  $ bench execute erpnextswiss.erpnextswiss.calendar.parse_holidays --kwargs "{'region': 'ZH', 'year': '2023'}"
#

from __future__ import unicode_literals
import frappe
from frappe import _
import requests

# Canton short codes -> OpenHolidays subdivision codes (ISO 3166-2)
REGIONS = {
    'AG': 'CH-AG',
    'AI': 'CH-AI',
    'AR': 'CH-AR',
    'BE': 'CH-BE',
    'BL': 'CH-BL',
    'BS': 'CH-BS',
    'FR': 'CH-FR',
    'GE': 'CH-GE',
    'GL': 'CH-GL',
    'GR': 'CH-GR',
    'JU': 'CH-JU',
    'LU': 'CH-LU',
    'NE': 'CH-NE',
    'NW': 'CH-NW',
    'OW': 'CH-OW',
    'SH': 'CH-SH',
    'SO': 'CH-SO',
    'SG': 'CH-SG',
    'SZ': 'CH-SZ',
    'TI': 'CH-TI',
    'TG': 'CH-TG',
    'UR': 'CH-UR',
    'VD': 'CH-VD',
    'VS': 'CH-VS',
    'ZG': 'CH-ZG',
    'ZH': 'CH-ZH',
    # Winterthur is a district within the Canton of Zurich
    'WT': 'CH-ZH'
}

HOST = "https://openholidaysapi.org"


@frappe.whitelist()
def parse_holidays(region, year):
    """Fetch all public holidays of a year from the OpenHolidays API.

    region: canton short code as defined in REGIONS, or an ISO 3166-2
            subdivision code such as 'CH-ZH'
    year:   four-digit year, e.g. '2025'
    """
    subdivision = REGIONS.get(region, region)

    params = {
        'countryIsoCode': 'CH',
        'validFrom': "{0}-01-01".format(year),
        'validTo': "{0}-12-31".format(year),
        'languageIsoCode': 'DE',
    }
    if subdivision:
        params['subdivisionCode'] = subdivision

    r = requests.get("{0}/PublicHolidays".format(HOST), params=params, timeout=30)
    if r.status_code != 200:
        frappe.throw(_("OpenHolidays API request failed with status {0}").format(r.status_code))

    holidays = []
    for h in r.json():
        # name entries look like [{'language': 'DE', 'text': 'Neujahrsfeiertag'}, ...]
        # prefer the German name, fall back to the first available one
        names = h.get('name') or []
        description = next(
            (n['text'] for n in names if n.get('language') == 'DE'),
            names[0]['text'] if names else ''
        )
        # ISO date YYYY-MM-DD -> DD.MM.YYYY (same format as before)
        date = '.'.join(reversed(h['startDate'].split('-')))
        holidays.append({
            'date': date,
            'description': description
        })

    return holidays
