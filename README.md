# Appdeck

Nederlandstalige ontdekgids voor selfhosted apps. Appdeck installeert niets en heeft geen toegang tot Docker.

- Apps uit awesome-selfhosted, de ZimaOS AppStore en LinuxServer.io
- Zoeken (ook in de uitleg), categorieën, filters en "Alternatief voor"
- Eigen markeringen (Interessant, Heb ik al) en nieuwe apps van deze week
- Updates van de uitleg met vooraf een kostenschatting
- Gerelateerde apps
- Etalage met populair op GitHub (wisselt dagelijks), grote updates, verse releases, stijgers en meest actieve apps
- Dagelijkse back-up in `/data/backups` (of de map uit `BACKUP_DIR`)
- Per app: Nederlandse uitleg, screenshots, compose (kopiëren of downloaden) en een link naar GitHub
- Nederlandse uitleg via de Claude API (Haiku), met kostenteller en budget per keer

## Installeren

Importeer `docker-compose.yml` in ZimaOS, kies een gebruikersnaam en wachtwoord en open poort 5750.
De eerste keer ophalen van de bronnen duurt een paar minuten. Vul daarna bij Instellingen je API-sleutel in en start de test met 10 apps.

## Gegevens

Alles staat in `/data`: catalogus, teksten, kosten en je API-sleutel (bestand met rechten 0600, niet versleuteld).
Appdeck is bedoeld voor je eigen netwerk. Zet je hem toch online, doe dat alleen via https.

## Bronnen

- [awesome-selfhosted-data](https://github.com/awesome-selfhosted/awesome-selfhosted-data), CC BY-SA 3.0
- [CasaOS-AppStore](https://github.com/IceWhaleTech/CasaOS-AppStore), Apache-2.0
- [LinuxServer.io](https://www.linuxserver.io), gegevens via api.linuxserver.io

Iconen: GitHub Octicons (MIT, zie `public/ico-LICENTIE.txt`).
