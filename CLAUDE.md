# Appdeck: werkafspraken voor Claude

- Eigenaar: Job. Altijd Nederlands. Rustig, één kleine genummerde stap tegelijk bij handelingen op de server; wacht op "done"/"check".
- Kondig vooraf aan wanneer een taak veel credits kost.
- Wat het is: Nederlandstalige ontdekgids voor selfhosted apps. Installeert niets, geen Docker-socket.
- Python (alleen PyYAML extra), frontend in `public/`. Vormgeving zoals Dock, Faster en MyPad.
- Compose en screenshots komen altijd uit een bron; nooit zelf verzinnen.
- Na elke wijziging: versie ophogen in `VERSIE`, CHANGELOG.md bijwerken, `python -m unittest discover -s tests`, commit + push.
- Image: GitHub Actions bouwt `ghcr.io/jobberns82/appdeck:latest` bij elke push naar main.
