# Nilan CTS150: serviceportens protokol og målte egenskaber

Fund fra arbejdet med broen, målt på ét anlæg i december 2026: en Genvex med "NILAN CTS-150 UI
version 3.0" og software 1.16. Protokollen er fundet ved at sniffe USB-trafikken (Wireshark +
USBPcap) mellem anlægget og Nilans *Installer PC Tool*. Intet af det er officiel dokumentation
fra Nilan.

## Forbindelse

- USB-B-hun i bunden af anlægget. Den melder sig som en STM32 Virtual COM Port (CDC-ACM),
  `0483:5740`, produkt "STM32 Virtual ComPort in FS Mode".
- Linux: `cdc_acm` binder selv, og porten bliver `/dev/ttyACM0` /
  `/dev/serial/by-id/usb-STMicroelectronics_STM32_Virtual_ComPort_in_FS_Mode_*`.
  Windows: vælg driveren "USB Serial Device" manuelt.
- Baudrate er ligegyldig (CDC); broen bruger 9600.
- Porten forsvinder, når anlægget mister strøm, og kommer igen, når anlægget er startet op.

## Kommandoer

```
Læs:   G XXX\r            -> +NNNNN\r\n
Skriv: S XXX +NNNNN\r     -> OK\r\n   (eller ERR)
```

- Ca. 100 ms pr. kommando. Anlægget udfører én kommando ad gangen: sendes flere i samme
  skrivning, udføres kun den første.
- Skrivning til en kun-læse-parameter (f.eks. `S GFI`) giver `ERR`.

## Parametre

Navnene i PC Tool-kolonnen er fra *Installer PC Tool*. Værdierne er fra det testede anlæg.
"Accepterer" er det interval, `S` svarer `OK` på (se "Grænser" nedenfor); "læs" = kun læsning.

| Param | PC Tool / betydning | Værdi | Accepterer |
|---|---|---|---|
| ALR | Alarmkode | 0 | læs |
| MBV | Softwareversion (116 = 1.16) | 116 | læs |
| GFI / GFO | Det trin, indblæsning/udsugning faktisk kører, inkl. fugt-boost (kun læsning) | 2 | læs |
| GT3 | Temperatur i udsugningsluften fra rummene | ca. 20–22 | læs |
| GT8 | Temperatur i udeluften (den koldeste af de tre) | | læs |
| GT4 | Temperatur i afkastet efter varmeveksleren (afrimning) | | læs |
| GRH | Relativ fugt i udsugningsluften, % | | læs |
| GBS | Bypass-status (viser ikke den manuelle bypass, se "Bypass") | 0 | læs |
| F1I–F4I | Fan level, indblæsning pr. trin, % | 32 / 52 / 77 / 88 | 0–100 |
| F1O–F4O | Fan level, udsugning pr. trin, % | 36 / 59 / 87 / 100 | 0–100 |
| RTS | Set-point, °C | 22 | 5–50 |
| LOT | Low (ukendt; intervallet tyder på en temperatur) | 0 | −3 til 1 |
| FCP | Cleaning (filterrens, sandsynligvis dage) | 360 | ikke testet |
| DST | Defrosting Start T, °C | 3 | 1–5 |
| DTI | Defrosting Start time | 5 | 1–10 |
| DSP | Defrosting Stop T, °C | 7 | 2–12 |
| DMT | Defrosting Maximal time | 30 | 5–60 |
| DDT | Defrosting Delay time | 300 | 15–760 |
| DBS | Defrosting Bypass state (0 = Close) | 0 | 0–1 |
| SWT | Summer/Winter Switch, °C | 13 | 5–30 |
| SWD | Summer/Winter Dead-band | 1 | 1–10 |
| LHL / HHL | Low / Hi humidity: trinnet fugtstyringen skifter til | 1 / 3 | 0–4 |
| FL0 | Ukendt | 0 | ikke testet |
| SVC | Service mode: 1 = manuel, 0 = normal | 0 | ikke testet |
| SFI / SFO | Manuel hastighed i service mode, % | | ikke testet |
| SBS | Bypass i service mode: 1 = åben, 0 = lukket (PC Tool's "Manual mode") | 0 | ikke testet |
| IFS / OFS | Ventilatorgrænser. **Rør dem ikke.** | 100 / 100 | **rør ikke** |

- Temperaturerne er hele grader. Negative værdier læses og skrives som `-00003` (set på LOT). GT8
  har vist −1 °C (2026-12-12), og værdien skifter jævnt mellem −1, 0 og 1 °C. Minusgrader læses
  altså, men er ikke sammenlignet med et separat termometer.
- **Placeringen af GT3/GT4/GT8** er bestemt ud fra PC Tool's diagram og et døgns målinger: GT8 var
  koldest (døgnmin 1 °C), GT4 lidt varmere (døgnmin 3 °C). Den er ikke målt med et separat
  termometer.
- Enhederne for afrimningstiderne og FCP er ukendte.
- **Grænser** (`limits_probe.py`, 2026-12-11): for hver indstilling er laveste og højeste værdi
  fundet ved halvering, med `S` og kontrol af tilbagelæsningen, og den oprindelige værdi er sat
  tilbage. Det forudsætter, at de accepterede værdier ligger i ét sammenhængende interval. Uden for
  intervallet svarer anlægget `ERR` og beholder den gamle værdi. Negative værdier skrives som
  `-00003` (accepteres af LOT). Trin-procenterne er kun testet på trin 4 (F4I/F4O); de andre trin
  antages at være ens. FCP og FL0 er ikke testet, fordi en skrivning måske nulstiller en
  filtertæller, og SVC/SFI/SFO/SBS og IFS/OFS heller ikke.
- **Listen er komplet:** en scanning af alle 33.696 navne `[A-Z][A-Z0-9][A-Z0-9]` med `G` gav
  præcis de 37 parametre ovenfor. Alle andre navne gav `ERR`.
- **Fugt-drejeknappen på panelet kan ikke læses.** Med knappen på 30 og på 45 var alle 37
  parametre ens. LHL/HHL er trinnene, fugtstyringen skifter til, ikke knappens grænse.
- **Udsugning er ca. 1,13 × indblæsning i alle fire trin** (36/32, 59/52, 87/77, 100/88). Det
  ligner en bevidst indregulering, sandsynligvis et let undertryk i boligen, så fugtig luft ikke
  presses ud i konstruktionen. Procenterne er ventilatorhastighed, ikke luftmængde. Bevar forholdet,
  hvis du skriver nye værdier.
- **Effekt pr. trin** (målt på stikket, drejeknap på 2): 32 % ≈ 10 W, 52 % ≈ 16 W, 77 % ≈ 36 W,
  88 % ≈ 58–60 W. Effekten stiger meget hurtigere end hastigheden, så springet 2 → 3 er størst.

## Afrimning

- **Anlægget melder ikke, når det afrimer.** Den fulde scanning fandt ingen parameter for det, og
  GFI/GFO viser kun trinnet. Kun indstillingerne kan læses: start under DST (3 °C) i DTI (5,
  formodentlig minutter), stop ved DSP (7 °C) eller efter DMT (30).
- Ifølge Nilans installationsvejledning (Comfort CT150/CT200, CTS150) er afrimning kun mulig, når
  udeluften (T8) er under 1 °C. DDT er minimumstiden mellem to afrimninger, og DBS er, om bypass
  står åben eller lukket under afrimningen (her lukket).
- **GT4 er afrimningssensoren.** I fire dage (december, udeluft ned til 0 °C) faldt GT4 til 2 °C
  flere gange, men aldrig under 3 °C i mere end 4,6 min i træk, og effekten lå fast på ca. 16 W.
  Der kom ingen afrimning i de dage.
- **Afrimningen er set (2026-12-12).** Med udeluft på −1 til 1 °C afrimede anlægget 5 gange på et
  døgn (00:25, 06:45, 15:54, 20:57, 22:08), mens broen stod på Auto og ikke skrev noget. Alle så
  ens ud:

  | | Før | Under (ca. 3 min) | Efter |
  |---|---|---|---|
  | GFI (indblæsning) | 1–2 | **0** | 2 |
  | GFO (udsugning) | 1–2 | 1–2, normalt 2 | 2 |
  | GT4 | 0–2 °C | stiger ca. 1 °C hvert 20.–30. sekund | 7–8 °C, så starter indblæsningen |
  | Effekt (stik) | 10–17 W | ca. 12 W | ca. 17 W |

  Indblæsningen stopper, og den varme udsugningsluft tør veksleren op, til GT4 når DSP (7 °C).
  Varigheden var 2,7–3,2 min, så DMT (30) blev ikke nået. GFI = 0 sker ikke på andre tidspunkter.
  Broen kan heller ikke give det, for den skriver kun trin-procenter (laveste 32 %). Det er
  derfor en sikker signatur. Desuden blev GFI = 0 set i 27 min 2026-12-11 kl. 17:28 (GT4 2 → 6 °C).
  Det var lige efter test af bypass og grænser med broen stoppet, så det er usikkert, om det var en
  afrimning, der løb til DMT.
- **Trin 1 ↔ 2 skifter hele tiden ved frost.** Når GT4 er 0–2 °C og udeluften −1 til 0 °C, skifter
  anlægget GFI og GFO hver for sig mellem trin 1 og 2 med få sekunders mellemrum, og effekten følger
  med (ca. 9–17 W). Det skete 2026-12-12 kl. 07–10, 17–19 og 21–22, op til ca. 390 skift i timen. I
  de varmere timer (GT4 3 °C og op) skete det ikke. Fugten lå fast på ca. 50 %, og broen stod på
  Auto, så det er anlæggets egen styring og ikke fugtstyringen. Formålet er sandsynligvis at holde
  veksleren fri for is, men det står ikke i de manualer, vi har set. Lyden er altså normal ved frost.
- Broens frostsikring (GT4 < 3 °C → Auto i 30 min) er ikke anlæggets afrimning. Den gør kun noget,
  når et trin fra HA er valgt. Ved frost vil den derfor slå et valgt trin fra med det samme.
- **En afrimning kan ikke startes udefra.** Den eneste vej ville være at skrive D-parametrene
  (f.eks. hæve DST), og det er utestet og gemmes permanent. Det er ikke prøvet.
- **Afrimningen kan ses i Home Assistant**:
  [ha_template_genvex_defrost.yaml](ha_template_genvex_defrost.yaml). Afrimning = GFI 0, mens GFO
  er 1 eller mere, og GT4 har været under DST inden for 40 min, holdt i 20 s. Den første udgave
  gættede ud fra effekten på stikket og et skift ned til trin 1. Den missede alle fem afrimninger og
  talte i stedet skiftene mellem trin 1 og 2 lige efter en afrimning med.
- Fugtstyringens trinskift ses i GFI/GFO, og effekten følger inden for få sekunder.

## Bypass

- **Anlægget har et 100 % bypass-spjæld.** Ifølge Nilans vejledninger leder det udeluften helt uden
  om varmeveksleren. Det åbner af sig selv, når rumtemperaturen (T3, her GT3) er over det ønskede
  set-point (RTS, 22 °C), i sommerdrift. Anlægget skifter mellem sommer og vinter, når udeluften i
  mere end 15 min har været over/under SWT ± SWD (13 ± 1 °C).
- **Testet 2026-12-11 med SBS i service mode** (`bypass_test.py`, udeluft 4 °C, rum 20 °C,
  ventilatorerne på trin 1's 32/36 % i 4 min):

  | | GT4 lige efter | 3 min senere |
  |---|---|---|
  | `S SBS +00001` (åben) | 4 → 8–9 °C | 6 °C, faldende |
  | Kontrol, SBS 0 (lukket) | 5 → 5 °C | 5 °C |

  Med åben bypass går der ingen kold luft gennem veksleren, så afkastet (GT4) bliver varmere.
  Kontrollen med samme hastighed viser, at det ikke skyldes ventilatorerne. Spjældet findes og
  flytter sig.
- **GBS forblev 0** under hele testen. Den viser altså ikke den manuelle bypass, sandsynligvis kun
  den automatiske (sommer). Ikke set endnu.
- SBS accepteres med `OK` og virker i service mode. Om den nulstilles af sig selv ved SVC 0 eller
  strømsvigt (som SFI/SFO), er ikke testet, så testen lukker altid med `S SBS +00000` og
  `S SVC +00000`. Målingerne fryser i service mode, så GT4 læses
  live lige efter.
- En natkøling i sommerhalvåret kan derfor bruge anlæggets egen bypass og blot sætte trinnet op.
- **Den automatiske bypass er ikke testet endnu.** Forsøget 2026-12-11 (udeluft 1 °C) med at sætte
  SWT og RTS ned strandede på, at SWT ikke kan sættes under 5: `S SWT -00003` og `S SWT +00000` til
  `+00004` gav `ERR`, og `+00005` gav `OK`. Med SWT 5 og SWD 1 skifter anlægget først til sommer, når
  udeluften er over 6 °C, så testen kræver en mildere dag. `summer_test.py` er klar til den.

## Måde 1: trin-procenterne (F1I–F4O), anbefalet

- En ændret `F2I`/`F2O` virker med det samme, når anlægget står på trin 2. Eksempel: 88/100 gav
  16 → 58 W.
- Anlægget forbliver i normal drift (SVC=0): målingerne er friske, og afrimning og fugtstyring
  kører.
- **Værdierne gemmes permanent** og overlever strømsvigt. Skriv derfor kun ved skift, og gendan de
  oprindelige værdier, når styringen slippes.
- 0 % accepteres, men stopper ikke ventilatorerne; de kører på inverterens minimum (ca. 8 W mod ca.
  10 W på trin 1). Drejeknappens 0 stopper på en anden måde.
- Fugtstyringen skifter selv trin (her 2 → 3 i 35–60 min ved høj fugt), og kører så det trins
  procenter.

## Måde 2: service mode (SVC/SFI/SFO), fravalgt

- `S SVC +00001` + `S SFI`/`S SFO` styrer hastigheden direkte og overstyrer drejeknappen, også på 0.
  Der er ingen timeout, og den bliver ved, hvis USB-kablet tages ud.
- **SVC, SFI og SFO nulstilles ved strømsvigt** (0/0/0 efter opstart). De ligger i RAM.
- **Ventilatorerne følger kun SFI/SFO, når værdien ændres.** At skrive den samme værdi igen gør
  ingenting, heller ikke efter SVC 0 → 1. Løsning: skriv først en værdi 1 % ved siden af og
  derefter den rigtige.
- **Målingerne fryser i service mode** (GT3/GT4/GT8/GRH/GFI/GFO). Værdierne er et øjebliksbillede,
  der tages, når SVC går 0 → 1. Et nyt billede kræver `S SVC +00000` efterfulgt af
  `S SVC +00001` (ca. 100 ms i normal drift), og det giver et hørbart hop i ventilatorerne, når
  trinnet afviger fra drejeknappen. At skrive SFI/SFO alene eller `S SVC +00001`, når SVC allerede
  er 1, giver intet nyt billede.
- Efter strømsvigt viser anlægget opstartsværdier (her fugt 30 %, GT3 22, GFI 1), indtil det har
  målt i normal drift, ca. 10 s. Sættes service mode med det samme, fryser de værdier.
- Det er uklart, om afrimning og fugtstyring kører i service mode.

`genvex_bridge_servicemode.py` er en fungerende bro efter måde 2 (±1 %-skub og nyt
øjebliksbillede hvert 300. s).

## Testscripts

Scriptene kræver, at broen er stoppet, fordi de bruger porten direkte.
- `freeze_test.py` / `refresh_test.py`: frosne målinger i service mode, og hvor længe SVC=0 skal
  vare.
- `sfi_test.py`: om SFI/SFO huskes gennem SVC-skift.
- `boot_read.py` / `boot_read_f.py`: læser registrene lige efter et strømsvigt (SVC/SFI/SFO hhv.
  F-værdierne).
- `bypass_test.py`: åbner bypass i service mode (SBS) i 4 min på trin 1's hastighed og læser GT4
  før og efter. `--control` gør det samme med lukket bypass. Log i `~/bypass_test.log`.
- `limits_probe.py`: finder det accepterede interval for hver skrivbar indstilling (se "Grænser")
  og gendanner alle værdier. Log i `~/limits_probe.log`.
- `summer_test.py`: sætter SWT 5 og RTS 18 (trin 2 på trin 1's hastighed), venter højst 30 min på,
  at bypass åbner af sig selv (GBS eller GT4 +3 °C), og gendanner alt. Stopper uden at ændre noget,
  hvis udeluften er for kold. Log i `~/summer_test.log`.
