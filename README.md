# J.A.R.V.I.S. Cloud

```
 iPhone (PWA + Action-knapp)                Skyen (Render, betalt instans)                Hjemme
 ┌──────────────────────┐   HTTPS/WSS   ┌───────────────────────────────┐   WSS (ut)   ┌─────────────────────┐
 │ HUD, chat, mikrofon  │◄─────────────►│ server.py  (FastAPI)          │◄────────────│ jarvis_client.py    │
 │ Nettleserstemme      │               │  ├ brain.py   Claude + verktøy│             │ (Windows, autostart)│
 │ Push-varsler         │◄── Web Push ──│  ├ 06:05 morgenrapport        │             └─────────────────────┘
 └──────────────────────┘               │  ├ AthleteData (MCP)          │   Shelly Cloud API
                                        │  ├ E-post: IMAP les, SMTP send│──────────────► Smartplugg ─► PC
                                        │  ├ game_agent.py  Claude + GPT│
                                        │  └ /data (10 GB disk): SQLite │
                                        │      + mitt-3d-spill/         │
                                        └───────────────────────────────┘
```

## Mappestruktur
```
jarvis-cloud/
├── server/
│   ├── server.py         API, WebSockets, scheduler, PWA-servering
│   ├── brain.py          Claude med fast verktøysett (PC, apper, e-post, rapport)
│   ├── game_agent.py     Spillagenten: Claude skriver filer, GPT vurderer, kun i GAME_DIR
│   ├── integrations.py   AthleteData-MCP, IMAP (lese e-post), Web Push, Whisper-reserve
│   ├── messaging.py      Bilder (GPT Image), WhatsApp (CallMeBot), e-postutkast + SMTP
│   ├── devices.py        Registrering av PC-klienter + kommando/svar over WebSocket
│   ├── power.py          Shelly-plugg med strømsikring
│   ├── store.py          SQLite + loggstrøm
│   ├── widgets.py        Vær (MET) og kalender (.ics)
│   ├── config.py         Alle innstillinger fra miljøvariabler
│   └── static/           index.html, app.js, style.css, sw.js, manifest, ikoner
├── client/
│   ├── jarvis_client.py  Kjører på PC-en
│   ├── apps.example.json Hvilke apper Jarvis får starte
│   └── install_windows.ps1
├── tools/gen_secrets.py
├── requirements.txt · .env.example · render.yaml
```

## 1. Kontoer og nøkler
| Tjeneste | Hva | Hvor |
|---|---|---|
| Anthropic | `ANTHROPIC_API_KEY` | console.anthropic.com |
| OpenAI | `OPENAI_API_KEY` (GPT-review i spillagenten, Whisper-reserve) | platform.openai.com |
| AthleteData | `ATHLETEDATA_API_KEY` (`sk_soma_…`) | athletedata.health/dashboard/mcp. **Abonnementet må være aktivt.** |
| E-post | `SMTP_SERVER`, `EMAIL_ADDRESS`, `EMAIL_PASSWORD` = **app-passord** | Gmail: myaccount.google.com/apppasswords · iCloud: account.apple.com → App-spesifikke passord |
| WhatsApp | `WHATSAPP_PHONE`, `WHATSAPP_APIKEY` | callmebot.com → «Free WhatsApp API»: send aktiveringsmeldingen fra telefonen din |
| Shelly | `SHELLY_SERVER`, `SHELLY_AUTH_KEY`, `SHELLY_DEVICE_ID` | Shelly-appen → Innstillinger → Autorisasjonsnøkkel for sky |

Kjør `pip install cryptography && python tools/gen_secrets.py` for tilgangsnøklene og VAPID-nøklene.

## 2. Test lokalt først
```bash
cd jarvis-cloud
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env    # lim inn verdiene
.venv/bin/uvicorn server:app --app-dir server --reload
# åpne http://127.0.0.1:8000 og lim inn JARVIS_APP_TOKEN
```

## 3. Publiser på Render
**A. Lag hemmelighetene** (én gang):
```bash
cd ~/mitt-3d-spill/jarvis-cloud
python3 -m pip install cryptography
python3 tools/gen_secrets.py      # skriver ut 4 linjer – lagre dem i et passordhvelv
```

**B. Legg koden på GitHub** (privat repo):
1. github.com/new → navn `jarvis-cloud` → **Private** → Create (uten README).
2. I Terminal:
```bash
cd ~/mitt-3d-spill/jarvis-cloud
git init && git add . && git status   # sjekk at .env IKKE står i lista
git commit -m "Jarvis Cloud"
git branch -M main
git remote add origin https://github.com/DITT-BRUKERNAVN/jarvis-cloud.git
git push -u origin main
```
GitHub ber om passord: bruk en *Personal access token* (github.com/settings/tokens), eller logg inn med GitHub Desktop.

**C. Opprett tjenesten på Render:**
1. dashboard.render.com → logg inn med GitHub → **New → Blueprint**.
2. Velg repoet `jarvis-cloud`. Render leser `render.yaml` (tjeneste, Frankfurt, 10 GB persistent disk på `/data`, spillet i `/data/mitt-3d-spill`).
3. Render ber om verdiene merket `sync: false`. Lim inn de fire fra `gen_secrets.py`, og API-nøklene du har.
   Felt du ikke bruker ennå (Shelly, e-post) kan stå tomme. Funksjonen er da bare av.
4. **Apply.** Første bygg tar et par minutter.

**D. Sjekk at den lever:**
- `https://DIN-APP.onrender.com/healthz` → `{"ok":true}`
- Render → Logs: `Cloud Brain online · brain:✓ game:✓ review:✓ …` viser hvilke funksjoner som er aktive.

**E. Oppdateringer:** `git add . && git commit -m "…" && git push`. Render ruller ut på nytt automatisk.

**Kostnad:** tjenesten bruker en betalt instans og en persistent disk (10 GB). Se gjeldende priser på render.com/pricing.
Spillagenten bruker Claude Opus 5.5 og GPT-tokens per jobb; grensene står i `GAME_MAX_*`.

**Har du allerede deployet med disk på `/var/data`?** Diskens innhold flyttes ikke automatisk når `mountPath` endres.
Enten behold `/var/data` (sett da `DATA_DIR=/var/data` og `GAME_DIR=/var/data/mitt-3d-spill`), eller godta at
`jarvis.db` (push-abonnementer og rapportbuffer) starter på nytt.

## 4. iPhone
1. Åpne Render-adressen i **Safari** → Del → **Legg til på Hjem-skjerm**.
2. Åpne JARVIS fra Hjem-skjermen (ikke Safari) og lim inn `JARVIS_APP_TOKEN`.
3. Trykk **Varsler** og tillat varsler. Web Push på iPhone virker bare fra en app på Hjem-skjermen.

**Action-knappen** (Snarveier-appen → ny snarvei):
1. *Dikter tekst* (språk: norsk)
2. *Hent innhold fra URL*: `https://DIN-APP.onrender.com/api/command`, metode POST,
   header `Authorization: Bearer <JARVIS_APP_TOKEN>`, JSON-felt `text` = Diktert tekst
3. *Hent ordbokverdi* `reply`
4. *Les opp tekst*

Innstillinger → Action-knapp → Snarvei → velg denne. Svaret leses da med iOS-stemmen.

## Stemme (Web Speech API)
- **Tale ut:** `speechSynthesis` i nettleseren. Gratis, ingen nøkkel. Velg stemme og tempo i Innstillinger.
  På iPhone: Innstillinger → Tilgjengelighet → Opplest innhold → Stemmer → Norsk, last ned en forbedret stemme.
- **Tale inn:** `SpeechRecognition` (`nb-NO`) i Chrome, Edge og Safari. Firefox mangler det; da brukes Whisper hvis
  `OPENAI_API_KEY` er satt. «Automatisk» bruker Whisper i Hjem-skjerm-appen på iPhone, der nettleserens
  talegjenkjenning har vært ustabil.
- **Personvern:** «gratis» betyr ikke lokalt. Chrome sender lyden til Google og Safari til Apple for gjenkjenning.
- **Auraen:** lytter (kula trekker seg sammen, resten dempes), tenker (spinner raskere), snakker (bølger i takt med
  ordgrensene fra talesyntesen). Nettleseren gir ikke ut lydsignalet fra talesyntese, så «takten» er en tilnærming.

## Bilder til WhatsApp
Si «generer et bilde av en rød drage over Vennesla og send det til telefonen min».
- **DALL·E 3 finnes ikke lenger** i OpenAI-API-et (skrudd av 12. mai 2026). Jarvis bruker `IMAGE_MODEL`
  (standard `gpt-image-2.6-flare`, rask; `gpt-image-2.6-sunburst` gir mer detaljer).
- **CallMeBot kan bare sende tekst**, og bare til ditt eget nummer. Bildet lagres derfor på disken, og du får en
  WhatsApp-melding med lenke (`https://DIN-APP.onrender.com/img/<tilfeldig>.png`). Lenken er lang og tilfeldig;
  den som har lenken kan se akkurat det bildet. Bildene slettes etter `IMAGE_TTL_DAYS` dager.
- Vil du ha selve bildet i WhatsApp (ikke lenke), må du bytte til en betalt leverandør med media-støtte, f.eks.
  Twilio eller WhatsApp Cloud API.
- Grense: `IMAGE_DAILY_LIMIT` bilder per døgn, så en feil ikke kan generere en stor regning.

## E-post
- **Lese:** «Les e-posten min» oppsummerer uleste e-poster (IMAP, skrivebeskyttet: ingenting markeres som lest).
  IMAP bruker samme konto som SMTP; serveren utledes (`smtp.gmail.com` → `imap.gmail.com`). Sett `IMAP_HOST` om din er annerledes.
- **Sende:** «Send en e-post til ola@example.com om at jeg kommer kl. 18». Jarvis lager et **utkast**, leser opp
  mottaker og emne og spør. Den sendes først når du trykker **Send** på utkastet i chatten, eller svarer «ja, send» i en
  ny melding. Dette håndheves i koden, ikke bare i instruksen til modellen: modellen kan ikke lage og sende i samme tur.
- Utkast som ikke er sendt forsvinner etter 24 timer.

## Kalender (iCloud)
Kalender-widgeten og «Hva skjer i dag?» leser `CALENDAR_ICS_URLS`. Slik får du lenken:
iPhone → Kalender → Kalendere → (i) ved kalenderen → slå på **Offentlig kalender** → Del lenke → lim inn i Render.
`webcal://`-lenker gjøres om til `https://` automatisk. Flere kalendere: skill med komma. Gjentakende avtaler støttes.
Kalenderen oppdateres hvert 5. minutt; iCloud kan selv bruke noen minutter på å publisere endringer.

## Spillagenten
Skriv en oppgave i **Spillagent**-kortet, eller si «Jarvis, be spillagenten legge til …».
1. Claude (`GAME_MODEL`) leser prosjektet og skriver filer i `/data/mitt-3d-spill` med fem verktøy:
   `list_files`, `read_file`, `write_file`, `delete_file`, `run_checks`.
2. `run_checks` parser JSON/HTML, sjekker at lokale `<script>`/`<link>` finnes, og kjører `node --check`
   (bare syntaks, koden kjøres ikke) hvis Node finnes på serveren.
3. GPT (`OPENAI_REVIEW_MODEL`) vurderer de endrede filene. Funn merket `[high]` eller feilende sjekker sendes tilbake
   til Claude for retting, maks `GAME_MAX_ROUNDS` runder.
4. **Last ned** gir hele spillmappen som zip. Åpne `index.html` lokalt (f.eks. `npx serve`) for å spille.

**Sikkerhet:** agenten kan ikke kjøre shell-kommandoer, installere pakker eller nå nettet. Alle stier valideres
(ingen `..`, absolutte stier, skjulte mapper, symlenker eller ukjente filtyper), så den kan bare skrive i
`GAME_DIR`. Før hver endring tas en kopi til `mitt-3d-spill/.jarvis/history/<jobb-id>/`. Spillet serveres
bevisst **ikke** fra Jarvis-domenet: KI-skrevet JavaScript på samme domene kunne lest tilgangsnøkkelen din.

**Hvorfor ikke «kjør testene selv»?** Å la en modell kjøre vilkårlige kommandoer på en offentlig server betyr at
én feil (eller en ondsinnet instruks i en fil den leser) kan slette disken, lese API-nøklene i miljøvariablene
eller bruke serveren til angrep. Vil du ha ekte kjøretester, kjør dem i en isolert sandbox (egen container uten
hemmeligheter og uten nettverk), ikke i Jarvis-prosessen.

## Dashbord-widgets
| Widget | Kilde | Oppsett |
|---|---|---|
| Vær | api.met.no (Meteorologisk institutt), oppdateres hvert 10. min | `MET_USER_AGENT` med din e-post. Annet sted: `WEATHER_LAT/LON/PLACE` |
| Kalender | `.ics`-lenker, oppdateres hvert 5. min. Gjentakende avtaler støttes | `CALENDAR_ICS_URLS` |
| CPU/RAM | `jarvis_client.py` måler hvert 5. sekund (psutil) | Automatisk når klienten er tilkoblet |
| Lys | Plugg nr. 2 (Shelly) | `SHELLY_LIGHT_DEVICE_ID` |
| Fokus | Klienten lukker apper fra `_focus_close` i *sin egen* `apps.json` | Rediger `apps.json` på PC-en |

Kalenderen gjør også at Jarvis kan svare på «Hva skjer i dag?».

**iCloud-kalender:** Kalender-appen på iPhone → Kalendere → (i) ved kalenderen → slå på **Offentlig kalender** → Del lenke.
NB: alle som har lenken kan se kalenderen. Lenken er lang og tilfeldig, men behandle den som et passord.

## 5. PC-en
**BIOS** (ASUS TUF B650-PLUS): Advanced → APM Configuration → **Restore AC Power Loss = Power On**.

**Smartpluggen** må tåle forbruket til PC-en og skjermen samlet. Sjekk merkingen på pluggen. Det er strømforbruket som teller, ikke at strømforsyningen er på 850 W.

**Hvordan av og på fungerer:**
- *«Skru på PC-en»*: pluggen slås på, og PC-en starter.
- *«Slå av PC-en»*: Windows avslutter normalt med 60 sekunders frist, og først når PC-en trekker under `PC_ON_WATTS` kuttes pluggen. Det gjør at neste «skru på» virker.
- **Jarvis kutter aldri strømmen mens PC-en trekker strøm.** Det beskytter SSD-en.

**Klienten:** kopier `client/` til PC-en og kjør `install_windows.ps1` i PowerShell. Fyll inn `.env` og `apps.json`.
- Klienten starter når du **logger inn**. Uten automatisk innlogging stopper PC-en på innloggingsskjermen.
- Windows kan bare åpne vinduer for en innlogget bruker, så apper kan ikke startes før du har logget inn.
- Automatisk innlogging er mulig, men da kan alle som setter seg ved PC-en bruke den.

## Sikkerhet
- Alt krever en lang, tilfeldig tilgangsnøkkel. PC-ene har sin **egen** nøkkel, ulik den på telefonen.
- PC-en kjører **aldri** kommandoer fra skyen. Den starter bare app-ID-er som står i *sin egen* `apps.json`.
- E-post leses skrivebeskyttet. Oppsummeringen lages av en modell **uten verktøy** og går rett til deg.
  En e-post du har mottatt kan derfor ikke få Jarvis til å sende e-post eller WhatsApp.
- Utgående e-post krever din bekreftelse (knapp eller «ja, send» i egen melding).
- `/img/…`-lenkene er de eneste adressene uten tilgangsnøkkel, og de viser bare ett bilde hver.
  En e-post som skriver «skru på PC-en» kan dermed ikke utløse noe.
- AthleteData-rapporten har bare tilgang til **lese**-verktøy. Den kan ikke endre treningsplanen eller sende økter til klokka.
- Sensitive data (e-post og helsedata) sendes til Anthropic for oppsummering. Spillkode sendes til Anthropic og OpenAI.

## Begrensninger
- **Stemmekvaliteten** avhenger av enheten. Norske stemmer finnes på iPhone/Mac og i Chrome (Google), men ikke alltid på Windows.
- **Kostnader:** hver kommando bruker Claude-tokens. En spillagent-jobb kan bruke mange tokens (Opus); juster `GAME_MAX_TOKENS`.
- **Spillagent-jobber** overlever ikke en deploy/omstart. Jobben merkes «avbrutt (omstart)», filene som allerede er skrevet blir liggende.
- **Én serverprosess:** behold `--workers 1`, fordi PC-tilkoblingene og planleggeren lever i samme prosess.
