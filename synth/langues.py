"""En-têtes de citation des messageries réglées dans une autre langue que le français ou l'anglais.

Un correspondant peut avoir une messagerie en allemand, en espagnol, en italien, en portugais ou en
néerlandais : le contenu du fil reste français, mais la ligne « a écrit » et les champs du bloc
« De / Envoyé / À / Objet » sont dans la langue de sa messagerie.
"""

from datetime import datetime

LANGUES = ("de", "es", "it", "pt", "nl")

JOURS = {
    "de": ("Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"),
    "es": ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"),
    "it": ("lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica"),
    "pt": ("segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo"),
    "nl": ("maandag", "dinsdag", "woensdag", "donderdag", "vrijdag", "zaterdag", "zondag"),
}
JOURS_ABR = {
    "de": ("Mo.", "Di.", "Mi.", "Do.", "Fr.", "Sa.", "So."),
    "es": ("lun", "mar", "mié", "jue", "vie", "sáb", "dom"),
    "it": ("lun", "mar", "mer", "gio", "ven", "sab", "dom"),
    "pt": ("seg.", "ter.", "qua.", "qui.", "sex.", "sáb.", "dom."),
    "nl": ("ma", "di", "wo", "do", "vr", "za", "zo"),
}
MOIS = {
    "de": ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November", "Dezember"),
    "es": ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"),
    "it": ("gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio", "agosto", "settembre", "ottobre", "novembre", "dicembre"),
    "pt": ("janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"),
    "nl": ("januari", "februari", "maart", "april", "mei", "juni", "juli", "augustus", "september", "oktober", "november", "december"),
}
MOIS_ABR = {
    "de": ("Jan.", "Feb.", "März", "Apr.", "Mai", "Juni", "Juli", "Aug.", "Sept.", "Okt.", "Nov.", "Dez."),
    "es": ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sept", "oct", "nov", "dic"),
    "it": ("gen", "feb", "mar", "apr", "mag", "giu", "lug", "ago", "set", "ott", "nov", "dic"),
    "pt": ("jan.", "fev.", "mar.", "abr.", "mai.", "jun.", "jul.", "ago.", "set.", "out.", "nov.", "dez."),
    "nl": ("jan", "feb", "mrt", "apr", "mei", "jun", "jul", "aug", "sep", "okt", "nov", "dec"),
}
# Champs du bloc d'en-tête : expéditeur, date, destinataire, copie, objet.
CHAMPS = {
    "de": ("Von:", "Gesendet:", "An:", "Cc:", "Betreff:"),
    "es": ("De:", "Enviado el:", "Para:", "CC:", "Asunto:"),
    "it": ("Da:", "Inviato:", "A:", "Cc:", "Oggetto:"),
    "pt": ("De:", "Enviado:", "Para:", "Cc:", "Assunto:"),
    "nl": ("Van:", "Verzonden:", "Aan:", "CC:", "Onderwerp:"),
}
# La messagerie simple (type Thunderbird) range les champs autrement et nomme la date « Date ».
CHAMPS_SIMPLES = {
    "de": ("Von:", "Datum:", "An:", "Kopie (CC):", "Betreff:"),
    "es": ("De:", "Fecha:", "Para:", "CC:", "Asunto:"),
    "it": ("Mittente:", "Data:", "A:", "Cc:", "Oggetto:"),
    "pt": ("De:", "Data:", "Para:", "Cc:", "Assunto:"),
    "nl": ("Van:", "Datum:", "Aan:", "CC:", "Onderwerp:"),
}
ORIGINE = {
    "de": "-----Ursprüngliche Nachricht-----",
    "es": "-----Mensaje original-----",
    "it": "-----Messaggio originale-----",
    "pt": "-----Mensagem original-----",
    "nl": "-----Oorspronkelijk bericht-----",
}
TRANSFERT_GMAIL = {
    "de": "---------- Weitergeleitete Nachricht ---------",
    "es": "---------- Mensaje reenviado ---------",
    "it": "---------- Messaggio inoltrato ---------",
    "pt": "---------- Mensagem encaminhada ---------",
    "nl": "---------- Doorgestuurd bericht ---------",
}
TRANSFERT_APPLE = {
    "de": "Anfang der weitergeleiteten Nachricht:",
    "es": "Inicio del mensaje reenviado:",
    "it": "Inizio messaggio inoltrato:",
    "pt": "Início da mensagem reencaminhada:",
    "nl": "Begin doorgestuurd bericht:",
}
TRANSFERT_SIMPLE = {
    "de": "-------- Weitergeleitete Nachricht --------",
    "es": "-------- Mensaje reenviado --------",
    "it": "-------- Messaggio Inoltrato --------",
    "pt": "-------- Mensagem encaminhada --------",
    "nl": "-------- Doorgestuurd bericht --------",
}
ORIGINE_MOBILE = {
    "de": "-------- Ursprüngliche Nachricht --------",
    "es": "-------- Mensaje original --------",
    "it": "-------- Messaggio originale --------",
    "pt": "-------- Mensagem original --------",
    "nl": "-------- Oorspronkelijk bericht --------",
}
# Pied ajouté par le téléphone d'un correspondant dont l'appareil est réglé dans cette langue.
MOBILES = {
    "de": ("Von meinem iPhone gesendet", "Gesendet von meinem Galaxy"),
    "es": ("Enviado desde mi iPhone", "Enviado desde mi Galaxy"),
    "it": ("Inviato da iPhone", "Inviato dal mio Galaxy"),
    "pt": ("Enviado do meu iPhone", "Enviado do meu Galaxy"),
    "nl": ("Verstuurd vanaf mijn iPhone", "Verzonden vanaf mijn Galaxy"),
}


def wrote(kind: str, lang: str, full: str, name: str, when: datetime) -> str:
    """La ligne « a écrit » : `kind` vaut gmail, apple ou simple (Thunderbird et les autres)."""
    d, m, y, hm = when.day, when.month - 1, when.year, f"{when.hour:02d}:{when.minute:02d}"
    day = JOURS_ABR[lang][when.weekday()]
    if kind == "gmail":
        return {
            "de": f"Am {day}, {d}. {MOIS_ABR['de'][m]} {y} um {hm} Uhr schrieb {full}:",
            "es": f"El {day}, {d} {MOIS_ABR['es'][m]} {y} a las {hm}, {full} escribió:",
            "it": f"Il giorno {day} {d} {MOIS_ABR['it'][m]} {y} alle ore {hm} {full} ha scritto:",
            "pt": f"Em {day}, {d} de {MOIS_ABR['pt'][m]} de {y} às {hm}, {full} escreveu:",
            "nl": f"Op {day} {d} {MOIS_ABR['nl'][m]} {y} om {hm} schreef {full}:",
        }[lang]
    if kind == "apple":
        return {
            "de": f"Am {d:02d}.{m + 1:02d}.{y} um {hm} schrieb {full}:",
            "es": f"El {d} {MOIS_ABR['es'][m]} {y}, a las {hm}, {full} escribió:",
            "it": f"Il giorno {d} {MOIS_ABR['it'][m]} {y}, alle ore {hm}, {full} ha scritto:",
            "pt": f"No dia {d} de {MOIS_ABR['pt'][m]} de {y}, às {hm}, {full} escreveu:",
            "nl": f"Op {d} {MOIS_ABR['nl'][m]} {y} om {hm} heeft {full} het volgende geschreven:",
        }[lang]
    yy = y % 100
    return {
        "de": f"Am {d:02d}.{m + 1:02d}.{yy:02d} um {hm} schrieb {name}:",
        "es": f"El {d}/{m + 1}/{yy:02d} a las {hm}, {name} escribió:",
        "it": f"Il {d:02d}/{m + 1:02d}/{yy:02d} {hm}, {name} ha scritto:",
        "pt": f"Em {d:02d}/{m + 1:02d}/{y} {hm}, {name} escreveu:",
        "nl": f"Op {d:02d}-{m + 1:02d}-{y} om {hm} schreef {name}:",
    }[lang]


def long_date(lang: str, when: datetime) -> str:
    """La date du champ « Envoyé » d'Outlook, dans la langue de la messagerie."""
    d, m, y, hm = when.day, when.month - 1, when.year, f"{when.hour:02d}:{when.minute:02d}"
    day = JOURS[lang][when.weekday()]
    return {
        "de": f"{day}, {d}. {MOIS['de'][m]} {y} {hm}",
        "es": f"{day}, {d} de {MOIS['es'][m]} de {y} {hm}",
        "it": f"{day} {d} {MOIS['it'][m]} {y} {hm}",
        "pt": f"{day}, {d} de {MOIS['pt'][m]} de {y} {hm}",
        "nl": f"{day} {d} {MOIS['nl'][m]} {y} {hm}",
    }[lang]
