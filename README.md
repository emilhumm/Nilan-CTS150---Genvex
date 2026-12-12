# Genvex / Nilan CTS150 i Home Assistant

Styr et Genvex-ventilationsanlæg med Nilan CTS150-styring (panel "NILAN CTS-150 UI version 3.0")
fra Home Assistant. Der skal ingen ændringer til i anlægget: en Raspberry Pi sidder med et
USB-kabel i anlæggets serviceport og taler med Home Assistant over MQTT. Tager man kablet ud, er
alt som før.

## Hvad du får i Home Assistant

- **Ventilation:** en vælger med `Auto (drejeknap)`, `1`, `1.5`, `2`, `2.5`, `3`, `3.5`, `4`.
- **Tidsboost:** trin 4 i 15, 30, 60 eller 120 minutter, derefter tilbage til valget.
- **Natkøling** og **hedebeskyttelse** til sommeren (se nedenfor).
- **Målinger hvert 5. sekund:**
  - temperatur i udsugningsluften (rum), i udeluften og i afkastet
  - luftfugtighed
  - det trin, anlægget faktisk kører
  - alarmkode og bypass
- **Diagnose:** anlæggets indstillinger (trin-procenter, afrimning, sommer/vinter, fugtstyring,
  softwareversion), kun til læsning.
- **Status:** "Styret fra HA" og "Frostsikring".

Alle entiteter oprettes automatisk via MQTT discovery under enheden **Genvex**.

## Sådan virker det

Serviceporten (USB-B i bunden af anlægget) er en STM32 Virtual COM Port med en simpel
ASCII-protokol, den samme som Nilans *Installer PC Tool* bruger:

```
G GT3\r          -> +00021\r\n      (læs)
S F2I +00052\r   -> OK\r\n          (skriv)
```

Broen ændrer **trin 2's ventilatorprocenter** (drejeknappen står på 2) i stedet for at bruge
anlæggets service mode. Det har tre fordele:

- målingerne er altid friske
- der er intet hop i ventilatorerne
- anlæggets egen afrimning og fugtstyring kører som normalt

| Valg | Trin 2 | Trin 3 (fugt-boost) |
|---|---|---|
| Auto | 52/59 % (normal) | 77/87 % (normal) |
| 1 | 32/36 % | 77/87 % |
| 2 | 52/59 % | 77/87 % |
| 3 | 77/87 % | 77/87 % |
| 4 | 88/100 % | 88/100 % |
| 1.5 / 2.5 / 3.5 | 42/48 / 65/73 / 83/94 % | 77/87 / 77/87 / 83/94 % |

Halve trin er midten mellem nabotrinnene. Målt på anlægget her: 1 = 10 W, 1.5 = 12 W, 2 = 16 W,
2.5 = 25 W, 3 = 36 W, 3.5 = 44 W, 4 = 59 W.

- **Fugt-boost:** anlægget skifter selv til trin 3 ved høj fugt. Et boost bliver aldrig
  langsommere end det valgte trin.
- **Gendannelse:** procenterne gemmes permanent i anlægget, så broen kun skriver ved skift. Den
  sætter de oprindelige værdier tilbage ved Auto, når den stopper, og når den starter.
- **Frostsikring:** falder afkasttemperaturen under 3 °C, skifter broen til Auto i 30 minutter.
- **Intet 0:** 0 % stopper ikke ventilatorerne. Helt stop = drejeknappen på 0.

Protokollen, parametrene og målingerne bag valgene står i [PROTOCOL.md](PROTOCOL.md).

### Tidsboost

`switch.genvex_tidsboost` kører trin 4 i den tid, `select.genvex_tidsboost_minutter` siger
(15/30/60/120), og slår så selv fra. Det er broen, der slutter det, så det virker også uden HA og
fortsætter efter en genstart. `sensor.genvex_tidsboost_slut` viser sluttidspunktet. Trinnet bliver
aldrig lavere end valget.

### Natkøling og hedebeskyttelse (sommer)

> **Ikke testet på et rigtigt anlæg endnu.** Begge bygger på Nilans vejledning: i sommerdrift
> åbner anlægget selv bypass, når rummet er varmere end set-pointet (`RTS`). Det er ikke set på
> anlægget endnu; `summer_test.py` tester det på en dag med over 6 °C ude.

Broen bruger set-pointet som kontakt for bypass: målet (f.eks. 19 °C) = bypass må åbne, 30 =
bypass holdes lukket, 22 = anlæggets eget (fra).

- **Natkøling** (`switch.genvex_natkoling`): slås til før en varm nat og fra af sig selv om
  morgenen (start- og sluttid kan vælges). Er det mindst 3 °C koldere ude end inde, og er rummet
  over målet (`number.genvex_natkoling_mal`), sætter broen set-pointet til målet og ventilatorerne
  på køletrinnet. Er det varmere ude end inde, holdes bypass lukket. Mindst 10 minutter mellem to
  skift og hysterese på alle grænser, så den ikke skifter frem og tilbage. Afvises i vinterdrift.
- **Hedebeskyttelse** (`select.genvex_hedebeskyttelse`, standard `Fra`): er det lige så varmt ude
  som inde eller varmere, holder broen bypass lukket (set-point 30), så varmeveksleren tager lidt
  af varmen fra udeluften. `Bypass lukket + trin 1` kører desuden trin 1 (kun når valget er Auto).
  Slipper, når det er 2 °C koldere ude. Natkølingen har forrang.

Set-pointet sættes tilbage til 22 °C, når broen stopper og starter.

## Hardware

- Raspberry Pi (testet på en Pi 1 Model B med Raspberry Pi OS Lite 32-bit, Debian 13 Trixie)
- USB A-til-B-kabel til anlæggets serviceport
- Home Assistant med Mosquitto-add-on'en og MQTT-integrationen

## Installation på Pi'en

```bash
sudo apt update && sudo apt install -y python3-serial python3-paho-mqtt

# Filerne til hjemmemappen. genvex.service bruger brugeren "pi" og /home/pi;
# ret User= og stierne i den, hvis broen skal køre som en anden bruger.
cp genvex_bridge.py genvex.service ~/
cp genvex.env.example ~/genvex.env && nano ~/genvex.env && chmod 600 ~/genvex.env

# Test først manuelt
set -a; . ~/genvex.env; set +a; python3 ~/genvex_bridge.py

# Installér som service
sudo cp ~/genvex.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now genvex
```

`genvex.env` indeholder `MQTT_HOST`, `MQTT_USER` og `MQTT_PASS`. Brug en separat HA-bruger
(Indstillinger > Personer > Brugere). Navnene `homeassistant` og `addons` er reserverede.

Filerne skal have LF-linjeskift. Repoet har `.gitattributes`, der sørger for det.

## Læs alle værdier

`readall.py` læser alle 37 kendte parametre (kun læsning) og skriver dem som `PARAM VÆRDI`.
Det er nyttigt til at notere dine egne trin-procenter, før du starter broen. Broen skal være
stoppet imens, fordi scriptet bruger porten direkte:

```bash
sudo systemctl stop genvex
python3 readall.py mine_params.txt
sudo systemctl start genvex
```

Betydningen af hver parameter står i [PROTOCOL.md](PROTOCOL.md).

## Alarm i Home Assistant

[ha_automation_genvex_offline.yaml](ha_automation_genvex_offline.yaml) sender en besked til
telefonen, hvis broen har været offline i 5 minutter, og igen, når den er tilbage. Ret
`notify.mobile_app_din_telefon` til din egen telefon (Udviklerværktøjer > Handlinger).

## Afrimning i Home Assistant

Anlægget melder ikke, når det afrimer, men det kan ses: indblæsningen står på trin 0, mens
udsugningen kører, i ca. 3 min. [ha_template_genvex_defrost.yaml](ha_template_genvex_defrost.yaml)
laver en sensor ud fra det. Ved frost skifter anlægget desuden selv hele tiden mellem trin 1 og 2.
Det er normalt. Baggrunden står under "Afrimning" i [PROTOCOL.md](PROTOCOL.md).

## Filer

| Fil | Hvad |
|---|---|
| `genvex_bridge.py` | Broen |
| `genvex.service` | systemd-unit |
| `genvex.env.example` | Skabelon til MQTT-indstillingerne |
| `ha_automation_genvex_offline.yaml` | Offline-alarm |
| `ha_template_genvex_defrost.yaml` | Afrimning (Home Assistant-skabeloner) |
| `genvex_bridge_servicemode.py` | Ældre version, der bruger service mode (målingerne fryser, et lille hop ved refresh) |
| `readall.py` | Læs alle parametre fra anlægget (kun læsning) |
| `genvex_pub.py`, `genvex_sub.py` | Send et valg / log alle `genvex/#`-beskeder |
| `*_test.py`, `boot_read*.py` | Testscripts fra arbejdet med protokollen |
| `PROTOCOL.md` | Protokol, parametre og målinger |
| `params_2026-12-08.txt` | Alle parametre fra et anlæg (software 1.16) |

## Advarsel

Det her skriver til ventilationsanlæggets indstillinger. Det er testet på ét anlæg (software
1.16). Brug det på eget ansvar.
- Notér dine egne trin-procenter med `readall.py`, før du starter. De oprindelige værdier står i `ORIGINAL`
  øverst i `genvex_bridge.py`. Er dine anderledes, så ret dem dér.
- Rør aldrig `IFS`/`OFS`.

## Licens

[MIT](LICENSE)
