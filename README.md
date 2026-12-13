# J.A.R.V.I.S. agent

## Start (Mac)
Pakk ut mappen, åpne Terminal i den og kjør:

    python3 oppstart.py

Første gang lager skriptet sitt eget Python-miljø (`.venv`), installerer alt, lager `jarvis_config.json`
med en hemmelig nøkkel og leter etter serveren din på Render. Finner det ingen server, kan du lime inn
Render-adressen én gang, eller trykke Enter for å kjøre alt lokalt på Macen. Deretter åpnes Jarvis i Safari.

Valg: `--lokal` (tving lokal server), `--ingen-nettleser`.

## Hva Jarvis kan
| Si / skriv | Hva skjer |
|---|---|
| «Åpne google-fane» | Ny fane med Google på Macen |
| «Søk på nettet etter Yr» | Google-søk i nettleseren |
| «Åpne Spotify» | Starter appen |
| «Send et bilde av en hund til WhatsApp» | Hundebilde legges på utklippstavlen og WhatsApp-chatten din åpnes. Du trykker Cmd+V og Enter selv |
| «Skriv et dikt med ChatGPT» | Svaret fra ChatGPT vises og leses opp (krever OpenAI-nøkkel) |
| «Hva står i kalenderen?» | Leser `Diverse ting som skjer.ics` fra skrivebordet |

Kalenderen leses fra skrivebordet og sendes til serveren automatisk, også når filen endres. Du trenger ikke GitHub.

**Sikkerhet:** Macen utfører bare handlingene over. Ingen terminalkommandoer kan sendes fra skyen.

## Stemme: Henrik (Premium)
Jarvis bruker bare den norske mannsstemmen Henrik. Finnes den ikke, svarer Jarvis med tekst og aldri med en damestemme.
Installer den slik: Systeminnstillinger → Tilgjengelighet → Opplest innhold → Systemstemme → Administrer stemmer → Norsk → Henrik (Premium).

## Nøkler
- **Lokalt:** fyll inn `anthropic_api_key` (full språkforståelse) og `openai_api_key` (ChatGPT) i `jarvis_config.json`.
  Valgfritt: `whatsapp_nummer` (f.eks. +4791234567) slik at chatten med deg selv åpnes direkte.
- **Render:** last opp mappen til et **privat** GitHub-repo, velg New → Blueprint i Render, og legg inn
  `JARVIS_TOKEN` (fra `jarvis_config.json`; oppstart.py legger den på utklippstavlen), `ANTHROPIC_API_KEY` og `OPENAI_API_KEY`.
  Neste gang du kjører oppstart.py finner den serveren selv.
