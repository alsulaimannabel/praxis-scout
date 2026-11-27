"""FIXTURE pages for tests. These are hand written and labelled FIXTURE.
They are not real practices and are never used by the live pipeline."""

FIXTURE_URL = "https://fixture-praxis.example/"
FIXTURE_URL_KONTAKT = "https://fixture-praxis.example/kontakt"

FIXTURE_PAGES = {
    FIXTURE_URL: (
        "FIXTURE Privatpraxis fuer Plastische und Aesthetische Chirurgie Dr. med. Beispiel\n"
        "Willkommen in unserer inhabergefuehrten Privatpraxis am Kurfuerstendamm in Berlin.\n"
        "Wir behandeln ausschliesslich Privatpatienten und Selbstzahler.\n"
        "Terminvereinbarung telefonisch unter 030 000000 oder per E-Mail.\n"
        "Unsere Leistungen: Facelift, Lidstraffung, Brustvergroesserung, Fettabsaugung, Botulinum und Filler.\n"
        "Beratungsgespraeche dauern bei uns 45 Minuten, damit alle Fragen beantwortet werden.\n"
    ),
    FIXTURE_URL_KONTAKT: (
        "FIXTURE Kontakt\nPrivatpraxis Dr. med. Beispiel\nKurfuerstendamm 1, 10719 Berlin\n"
        "Telefon 030 000000\nE-Mail praxis@fixture-praxis.example\n"
        "Sprechzeiten Montag bis Freitag 9 bis 18 Uhr. Eine Online-Terminbuchung bieten wir derzeit nicht an.\n"
    ),
}
