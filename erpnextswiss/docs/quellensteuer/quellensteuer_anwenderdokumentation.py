# -*- coding: utf-8 -*-
"""Quellensteuer – Anwenderdokumentation als PDF.

Erzeugt Quellensteuer_Anwenderdokumentation.pdf neben dieser Datei:

    pip install reportlab
    python3 quellensteuer_anwenderdokumentation.py

Benötigt die Schriften Liberation Sans und DejaVu Sans Mono (Debian/Ubuntu:
fonts-liberation, fonts-dejavu-core); sonst die Pfade LIB und DEJA anpassen.
"""
import os

from reportlab.graphics.shapes import Drawing, Line, Polygon, Rect, String
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (BaseDocTemplate, Frame, KeepTogether, ListFlowable, ListItem, PageTemplate,
                                Paragraph, Spacer, Table, TableStyle)

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "Quellensteuer_Anwenderdokumentation.pdf")
LIB = "/usr/share/fonts/truetype/liberation/"
DEJA = "/usr/share/fonts/truetype/dejavu/"

INK = colors.HexColor("#1A2226")
MUTED = colors.HexColor("#5A666B")
RULE = colors.HexColor("#C9D2D0")
SOFT = colors.HexColor("#EFF3F2")
ACCENT = colors.HexColor("#1F5C73")

for name, filename in (("Sans", "LiberationSans-Regular.ttf"), ("Sans-Bold", "LiberationSans-Bold.ttf"),
                       ("Sans-Italic", "LiberationSans-Italic.ttf")):
    pdfmetrics.registerFont(TTFont(name, LIB + filename))
for name, filename in (("Mono", "DejaVuSansMono.ttf"), ("Mono-Bold", "DejaVuSansMono-Bold.ttf")):
    pdfmetrics.registerFont(TTFont(name, DEJA + filename))
pdfmetrics.registerFontFamily("Sans", normal="Sans", bold="Sans-Bold", italic="Sans-Italic")

styles = getSampleStyleSheet()
BODY = ParagraphStyle("body", parent=styles["Normal"], fontName="Sans", fontSize=9.5, leading=13.5,
                      textColor=INK, alignment=TA_LEFT, spaceAfter=5)
H1 = ParagraphStyle("h1", parent=BODY, fontName="Sans-Bold", fontSize=13, leading=16, textColor=ACCENT,
                    spaceBefore=11, spaceAfter=5, keepWithNext=1)
H2 = ParagraphStyle("h2", parent=BODY, fontName="Sans-Bold", fontSize=10.5, leading=14, spaceBefore=8, spaceAfter=3,
                    keepWithNext=1)
TITLE = ParagraphStyle("title", parent=BODY, fontName="Sans-Bold", fontSize=22, leading=26, spaceAfter=2)
LEDE = ParagraphStyle("lede", parent=BODY, fontSize=10.5, leading=15, textColor=MUTED, spaceAfter=1)
CELL = ParagraphStyle("cell", parent=BODY, fontSize=9, leading=12, spaceAfter=0)
CELL_B = ParagraphStyle("cellb", parent=CELL, fontName="Sans-Bold")
CODE = ParagraphStyle("code", parent=BODY, fontName="Mono", fontSize=8.5, leading=12, textColor=INK,
                      backColor=SOFT, borderPadding=6, spaceBefore=3, spaceAfter=6)
CAPTION = ParagraphStyle("caption", parent=BODY, fontSize=8.5, leading=11, textColor=MUTED, spaceBefore=2, spaceAfter=8)


def bullets(items, style=BODY):
    return ListFlowable([ListItem(Paragraph(text, style), leftIndent=12) for text in items],
                        bulletType="bullet", start="\u2022", bulletFontName="Sans", bulletFontSize=9,
                        bulletColor=ACCENT, leftIndent=11, bulletOffsetY=-1, spaceAfter=7)


def table(rows, widths, header=True):
    data = [[Paragraph(cell, CELL_B if (header and index == 0) else CELL) for cell in row]
            for index, row in enumerate(rows)]
    style = [("VALIGN", (0, 0), (-1, -1), "TOP"),
             ("LINEBELOW", (0, 0), (-1, -2), 0.4, RULE),
             ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
             ("LEFTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 5)]
    if header:
        style += [("BACKGROUND", (0, 0), (-1, 0), SOFT), ("LINEBELOW", (0, 0), (-1, 0), 0.8, RULE)]
    return Table(data, colWidths=widths, style=TableStyle(style), hAlign="LEFT",
                 repeatRows=1 if header else 0, spaceAfter=7)


def mono(text):
    return '<font name="Mono" size="8">%s</font>' % text.replace(" ", "\u00a0")


def tech(label, name):
    return '%s<br/><font name="Mono" size="7.5" color="#5A666B">%s</font>' % (label, name)


def box(drawing, x, y, width, height, title, subtitle=None, filled=False):
    drawing.add(Rect(x, y, width, height, strokeColor=ACCENT if filled else INK, strokeWidth=0.9,
                     fillColor=SOFT if filled else colors.white))
    centre = x + width / 2
    drawing.add(String(centre, y + (height / 2 + (2 if subtitle else -3.5)), title, fontName="Sans-Bold",
                       fontSize=8.5, fillColor=INK, textAnchor="middle"))
    if subtitle:
        drawing.add(String(centre, y + height / 2 - 9, subtitle, fontName="Sans", fontSize=7.5,
                           fillColor=MUTED, textAnchor="middle"))


def arrow(drawing, x, y_from, y_to, label=None):
    drawing.add(Line(x, y_from, x, y_to + 5, strokeColor=MUTED, strokeWidth=0.9))
    drawing.add(Polygon([x - 3, y_to + 6, x + 3, y_to + 6, x, y_to], fillColor=MUTED, strokeColor=MUTED))
    if label:
        drawing.add(String(x + 7, (y_from + y_to) / 2 - 2, label, fontName="Sans", fontSize=7.5, fillColor=MUTED))


def import_diagram():
    drawing = Drawing(430, 206)
    steps = [("ESTV-ZIP-Datei", "Tarife eines Kantons oder aller 26 Kantone", False, "hochladen"),
             ("Quellensteuertarif-Import", "prüft Aufbau, Revision und Prüfsumme", False, "pro Kanton"),
             ("Quellensteuertarif", "eine Revision je Kanton und Jahr", True, "Codeverzeichnis"),
             ("Quellensteuertarif-Code", "rund 170 Tarifcodes je Kanton", True, "beim ersten Gebrauch"),
             ("Quellensteuertarif-Satz", "Tarifstufen, lokal gespeichert", True, None)]
    height, gap = 30, 14
    top = 206
    for index, (title, subtitle, filled, label) in enumerate(steps):
        y = top - (index + 1) * height - index * gap
        box(drawing, 60, y, 310, height, title, subtitle, filled)
        if label:
            arrow(drawing, 215, y, y - gap, label)
    return drawing


def calculation_diagram():
    drawing = Drawing(430, 157)
    steps = [("Lohnarten der Abrechnung", "nach Quellensteuer-Art summiert", "mit den Mitarbeiterdaten"),
             ("Satzbestimmendes Einkommen", "30-Tage-Regel, 180 Stunden, Teilzeit, 13. Monatslohn", "Tarif des Kantons"),
             ("Tarifstufe und Steuersatz", "aus der Tarifdatei der ESTV", "abzüglich bereits abgezogener Steuer"),
             ("Abzug auf der Abrechnung", "Quellensteuer und Quellensteuer Korrektur", None)]
    height, gap = 28, 15
    top = 157
    for index, (title, subtitle, label) in enumerate(steps):
        y = top - (index + 1) * height - index * gap
        box(drawing, 60, y, 310, height, title, subtitle, index == 3)
        if label:
            arrow(drawing, 215, y, y - gap, label)
    return drawing


def page_furniture(canvas, doc):
    canvas.saveState()
    canvas.setFont("Sans", 7.5)
    canvas.setFillColor(MUTED)
    canvas.drawString(20 * mm, 12 * mm, "Quellensteuer – Anwenderdokumentation")
    canvas.drawRightString(A4[0] - 20 * mm, 12 * mm, "Seite %d" % doc.page)
    canvas.setStrokeColor(RULE)
    canvas.setLineWidth(0.4)
    canvas.line(20 * mm, 15 * mm, A4[0] - 20 * mm, 15 * mm)
    canvas.restoreState()


story = [
    Paragraph("Quellensteuer", TITLE),
    Paragraph("Anwenderdokumentation für die Lohnbuchhaltung", LEDE),
    Paragraph("ERPNextSwiss · Stand November 2026", CAPTION),

    Paragraph("1. Was das Modul macht", H1),
    Paragraph("Das Modul berechnet die Quellensteuer automatisch auf jeder Gehaltsabrechnung. Grundlage sind die "
              "offiziellen Tarifdateien der Eidgenössischen Steuerverwaltung (ESTV) und die Regeln des "
              "Kreisschreibens Nr. 45. Das Modul ist erst aktiv, wenn es in den Quellensteuer-Einstellungen "
              "eingeschaltet wird; vorher verändert es keine Abrechnung.", BODY),
    bullets(["<b>Monatsmodell</b> – in den meisten Kantonen: jeder Monat wird für sich besteuert.",
             "<b>Jahresmodell</b> – FR, GE, TI, VD und VS: der Steuersatz richtet sich nach dem Einkommen des "
             "ganzen Jahres."]),
    Paragraph("Rückwirkende Korrekturen", H2),
    Paragraph("Die steuerlichen Angaben einer Person werden mit Gültigkeitsdatum geführt. Wird eine Änderung erst "
              "später gemeldet – zum Beispiel eine Heirat – rechnet das System die betroffenen Monate neu und bucht "
              "die Differenz auf der nächsten Abrechnung. Dasselbe geschieht, wenn die ESTV einen korrigierten "
              "Tarif veröffentlicht und dieser importiert wird.", BODY),

    Paragraph("2. Tarifdaten", H1),
    bullets(["<b>Bezug:</b> Tarifdateien der ESTV (Recordformat D_DVS 0005), als ZIP je Kanton oder als Gesamtarchiv "
             "aller 26 Kantone, erhältlich auf estv.admin.ch.",
             "<b>Import:</b> Datei im <b>Quellensteuertarif-Import</b> hochladen und <b>Import</b> starten. Der Import "
             "läuft im Hintergrund; das Protokoll zeigt je Kanton das Ergebnis.",
             "<b>Revision:</b> Kanton, Jahr und Erstellungsdatum aus dem Dateikopf bestimmen die Revision. Eine "
             "Prüfsumme schützt vor stillen Änderungen: dieselbe Revision mit denselben Daten wird übersprungen, "
             "dieselbe Revision mit abweichenden Daten bricht den Import ab, ohne etwas zu speichern.",
             "<b>Speicherung:</b> Gespeichert werden zunächst nur Kopfdaten, Codeverzeichnis, Bezugsprovisionen und "
             "Medianwert. Die einzelnen Tarifstufen eines Tarifcodes werden beim ersten Gebrauch aus der "
             "hochgeladenen Datei nachgeladen. Die hochgeladene ZIP-Datei darf deshalb nicht gelöscht werden."]),
    KeepTogether([import_diagram(),
                  Paragraph("Weg der Tarifdaten vom Download bis zur fertig gespeicherten Tarifstufe.", CAPTION)]),

    Paragraph("3. Datenobjekte (DocTypes)", H1),
    Paragraph("Die deutschen Bezeichnungen erscheinen in der Oberfläche, die technischen Namen in Berichten, "
              "Schnittstellen und im Quellcode.", BODY),
    table([["Objekt / DocType", "Inhalt"],
           [tech("Quellensteuer-Einstellungen", "QST Settings"),
            "Schalter, Lohnarten für Abzug und Korrektur, Startdatum, Korrekturregeln"],
           [tech("Quellensteuer-Kanton", "QST Canton"),
            "die 26 Kantone mit ihrem Berechnungsmodell (Monats- oder Jahresmodell)"],
           [tech("Quellensteuer-Abrechnung Kanton", "QST Canton Account"),
            "je Firma und Kanton: Kundennummer und Code der Bezugsprovision"],
           [tech("Quellensteuertarif-Import", "QST Tariff Import"), "hochgeladene Datei, Status und Protokoll"],
           [tech("Quellensteuertarif", "QST Tariff"),
            "eine Revision der ESTV mit Prüfsumme, Bezugsprovisionen und Medianwert"],
           [tech("Quellensteuertarif-Code", "QST Tariff Code"), "die in der Datei enthaltenen Tarifcodes"],
           [tech("Quellensteuertarif-Satz", "QST Tariff Rate"),
            "die Tarifstufen: Einkommen ab, Tarifschritt, Kinder, Mindeststeuer, Satz"],
           [tech("Quellensteuerdaten Mitarbeiter", "QST Employee Record"),
            "Tabelle im Mitarbeiter (Child-Tabelle): steuerliche Angaben, gültig ab dem 1. eines Monats"],
           [tech("Quellensteuer-Detail Gehaltsabrechnung", "QST Slip Detail"),
            "Tabelle in der Abrechnung (Child-Tabelle): Berechnung und Steuerjournal je Monat"]],
          [62 * mm, 98 * mm]),
    Paragraph("<b>Zusatzfelder:</b> %s" % " · ".join(mono(name) for name in
              ("Employee.qst_records", "Salary Slip.qst_hours", "Salary Slip.qst_skip", "Salary Slip.qst_details",
               "Salary Slip.qst_calculation", "Salary Component.qst_type")), BODY),

    Paragraph("4. Einrichtung", H1),
    bullets(["<b>Quellensteuer-Einstellungen:</b> aktivieren, Startdatum setzen, die beiden Abzugs-Lohnarten "
             "(Quellensteuer und Quellensteuer Korrektur) hinterlegen, minimale Korrektur, Auszahlungsrhythmus des "
             "13. Monatslohns und Vorjahreskorrekturen bis Monat festlegen.",
             "<b>Lohnarten:</b> im Feld <b>Quellensteuer-Art</b> kennzeichnen als Periodisch, Aperiodisch, "
             "13. Monatslohn oder Ersatzeinkünfte. Spesen bleiben leer, sie sind kein Lohn. Ein monatlich "
             "ausbezahlter Anteil des 13. Monatslohns gilt als <b>Periodisch</b>, nicht als 13. Monatslohn.",
             "<b>Gemeinden und Postleitzahlen</b> einmalig importieren; die Dateien liegen der App bei. Sie werden "
             "für die BFS-Nummer in der Abrechnung und für das Vorausfüllen aus der Adresse benötigt.",
             "<b>Tarife</b> des Lohnjahres importieren.",
             "<b>Konten:</b> jede Lohnart braucht je Firma ein Konto, sonst bricht die Lohnbuchung ab."]),

    Paragraph("5. Angaben zur Person", H1),
    Paragraph("Im Mitarbeiter wird je Änderung eine Zeile erfasst, gültig ab dem 1. eines Monats. Bestehende Zeilen "
              "werden nicht überschrieben: Für eine Änderung wird eine neue Zeile hinzugefügt, damit die Historie "
              "erhalten bleibt und frühere Monate nachvollziehbar sind.", BODY),
    table([["Feld", "Bedeutung"],
           ["Quellensteuerpflichtig", "steuerpflichtig an der Quelle; endet mit Niederlassungsbewilligung C, "
                                      "Einbürgerung oder Heirat mit einer entsprechend berechtigten Person"],
           ["Kanton und Gemeinde", "Wohnsitz der Person. Beide Felder werden aus der Postleitzahl in der Adresse "
                                   "vorgeschlagen und können überschrieben werden"],
           ["Tarifgruppe", "A bis H; für Grenzgänger L–Q (Deutschland), R–V (Italien) und SF (Frankreich)"],
           ["Kinder und Kirchensteuer", "ergeben zusammen mit der Tarifgruppe den Tarifcode, zum Beispiel A0N"],
           ["Stundenlohn", "die Satzbestimmung erfolgt über Stundenlohn mal 180 Stunden"],
           ["Weitere Erwerbstätigkeit", "Gesamtbeschäftigungsgrad, Umrechnung auf 100 Prozent, weiteres "
                                        "Bruttoeinkommen oder Medianwert bei unbestimmbarem Pensum"],
           ["Vorgabe Steueramt", "fester Satz oder fester Betrag gemäss Verfügung, mit Referenz der Verfügung"],
           ["Grenzgängerbescheinigung gültig bis", "ohne gültige Bescheinigung für den Monat wird der ordentliche "
                                                   "Tarif angewendet"]],
          [48 * mm, 112 * mm]),
    Paragraph("<b>Woher die Angaben stammen:</b> Anmeldung zur Quellensteuer und Tarifmitteilung des kantonalen "
              "Steueramts, Ausländerausweis, Zivilstand und Kinderzulagen. Der Tarifcode lässt sich nicht aus einem "
              "früher verwendeten Steuersatz ableiten – derselbe Satz kommt in mehreren Tarifgruppen vor.", BODY),

    Paragraph("6. Ablauf im Lohnlauf", H1),
    KeepTogether([calculation_diagram(),
                  Paragraph("Von den Lohnarten über das satzbestimmende Einkommen zum Abzug auf der Abrechnung.",
                            CAPTION)]),
    bullets(["Frühere Monate des laufenden Jahres werden mit den heutigen Angaben und dem neuesten Tarif neu "
             "gerechnet. Die Differenz erscheint als eigene Korrekturzeile auf der aktuellen Abrechnung.",
             "<b>Nicht korrigiert</b> werden Monate vor dem Startdatum, Abrechnungen mit der Markierung "
             "<b>Quellensteuer überspringen</b> sowie Monate, für die bereits eine spätere Abrechnung gebucht ist. "
             "Im letzten Fall erscheint ein Hinweis mit dem offenen Betrag.",
             "Kann die Steuer nicht bestimmt werden – etwa weil der Tarif fehlt – lässt sich die Abrechnung "
             "speichern, aber nicht buchen.",
             "Im Lohnlauf erscheint beim Speichern ein Hinweis auf betroffene Personen. Die Schaltfläche "
             "<b>Quellensteuer prüfen</b> zeigt alle offenen Fälle, bevor die Abrechnungen erstellt werden."]),

    Paragraph("7. Ergebnis prüfen", H1),
    Paragraph("<b>Gehaltsabrechnung, Abschnitt Quellensteuer:</b> je Periode eine Zeile mit Tarifcode, steuerbarem "
              "Einkommen, satzbestimmendem Einkommen, Tarifstufe, Satz, geschuldeter Steuer, bereits abgezogenem "
              "Betrag und Differenz. Darunter steht die Berechnung in Worten:", BODY),
    Paragraph("Monatsmodell · Steuerbar 6'768.00 · satzbestimmendes Einkommen 6'768.00 ·<br/>"
              "A0N 7.55% ab 6'751.00 · Steuer 510.98", CODE),
    Paragraph("<b>Bericht Quellensteuer-Abrechnung:</b> je Kanton und Monat, mit AHV-Nummer, Geburtsdatum, "
              "BFS-Nummer, Ein- und Austritt, Tarifcode, steuerbarem Einkommen, Satz und Steuer. Die Auswertung "
              "zeigt zusätzlich die Bezugsprovision und den Zahlbetrag an den Kanton und lässt sich drucken oder "
              "nach Excel exportieren.", BODY),

    Paragraph("8. Nicht enthalten", H1),
    bullets(["kantonale Abrechnungsformulare – mitgeliefert wird eine allgemeine Druckvorlage",
             "im Ausland geleistete Arbeitstage",
             "Taglohn",
             "elektronische Übermittlung an die Steuerbehörden (ELM/Swissdec)"]),

    Paragraph("9. Begriffe", H1),
    table([["Begriff", "Bedeutung"],
           ["Steuerbares Einkommen", "Betrag, auf den der Steuersatz angewendet wird"],
           ["Satzbestimmendes Einkommen", "Einkommen, das den Steuersatz bestimmt. Es weicht vom steuerbaren "
                                          "Einkommen ab, wenn umgerechnet werden muss – etwa bei Stundenlohn, "
                                          "Teilzeit mit weiterer Erwerbstätigkeit oder bei Ein- und Austritt "
                                          "während des Monats"],
           ["Tarifcode", "Kennzeichen aus Tarifgruppe, Anzahl Kinder und Kirchensteuer. A0N steht für ledig, "
                         "keine Kinder, ohne Kirchensteuer"],
           ["Tarifstufe und Tarifschritt", "Einkommensband der Tarifdatei, in der Regel 50 Franken breit. "
                                           "Innerhalb des Bandes gilt derselbe Satz"],
           ["Mindeststeuer", "Betrag, den einzelne Kantone je Monat mindestens erheben"],
           ["Medianwert", "Vergleichswert des Kantons zum Tarif C. Er dient als satzbestimmendes Einkommen, "
                          "wenn sich das Pensum einer Nebenbeschäftigung nicht bestimmen lässt"],
           ["Ersatzeinkünfte", "über den Arbeitgeber ausbezahlte Taggelder bei Krankheit oder Unfall; "
                               "sie sind steuerbar"],
           ["Bezugsprovision", "Entschädigung des Arbeitgebers für die Abrechnung der Quellensteuer; "
                               "sie wird im Bericht ausgewiesen"]],
          [45 * mm, 115 * mm]),
]

document = BaseDocTemplate(OUT, pagesize=A4, title="Quellensteuer – Anwenderdokumentation",
                           author="libracore", subject="Quellensteuer in ERPNext",
                           leftMargin=20 * mm, rightMargin=20 * mm, topMargin=18 * mm, bottomMargin=20 * mm)
frame = Frame(document.leftMargin, document.bottomMargin, document.width, document.height, id="main")
document.addPageTemplates([PageTemplate(id="all", frames=[frame], onPage=page_furniture)])
document.build(story)
print("written:", OUT, os.path.getsize(OUT), "bytes")
