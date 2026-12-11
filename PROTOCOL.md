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

- Temperaturerne er hele grader. Negative værdier læses og skrives som `-00003` (set på LOT); om
  temperaturerne under 0 °C læses rigtigt, er ikke set endnu.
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
  Der kom altså ingen afrimning, og der er endnu ikke set en.
- Broens frostsikring (GT4 < 3 °C → Auto i 30 min) er ikke anlæggets afrimning. Den gør kun noget,
  når et trin fra HA er valgt.
- **En afrimning kan ikke startes udefra.** Den eneste vej ville være at skrive D-parametrene
  (f.eks. hæve DST), og det er utestet og gemmes permanent. Det er ikke prøvet.
- **Afrimningen kan gættes i Home Assistant** ud fra GT4 og effekten på stikket:
  [ha_template_genvex_defrost.yaml](ha_template_genvex_defrost.yaml). Først når GT4 har været
  kold, tæller et fald i effekten under det normale for det trin, anlægget melder (så fugtstyringens
  trinskift ikke tæller). Det samme gør et skift ned til trin 1, mens GT4 stiger. Signaturen er et
  gæt, indtil en rigtig afrimning er set.
- Fugtstyringens trinskift ses i GFI/GFO, og effekten følger inden for få sekunder. Normale
  trinskift ligger kun 1–4 s under 75 % af den forventede effekt.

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
