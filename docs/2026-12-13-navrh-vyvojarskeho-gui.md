# Návrh: vývojárske GUI mapovania (Rerun, stav telefónu, súhrny)

**Verzia:** 0.4.1-alpha · **Dátum:** 2026-12-13 · **Stav:** návrh schválený, implementácia
nezačatá

Monitor z [domáceho testu](2026-12-12-navrh-domaceho-testu-mapovania.md) funguje, ale počas
prvého prechodu doma bol neprehľadný. Pokrytie bol malý obrázok s bunkami ako pixely, stav
telefónu chýbal úplne a po prechode neostalo nič, čo by sa dalo porovnať s ďalším behom.
Tento návrh rieši **prehľad počas skenovania** a **súhrny na meranie**. Vyhodnotenie mapy
a lokalizácie v Rerune príde v samostatnom kroku.

## Rozhodnutia

| otázka | rozhodnutie |
|---|---|
| účel | naživo počas skenovania + súhrny prechodov na meranie; vyhodnotenie mapy a lokalizácie neskôr |
| zmena appky | áno: telefón posiela stav (batéria, teplota, miesto, fps, snímky) |
| ako sa na notebook pozerá | zblízka, notebook sa nosí so sebou, takže layout môže byť podrobný |
| technika | všetko v Rerune, karty; stav ako Markdown text (nie webová stránka ani terminál) |

## 1. Appka: správa `stat`

`MonitorLink` posiela raz za sekundu, len keď monitor počúva, novú správu podľa
[`protocol.py`](../tools/mapping/protocol.py):

```json
{"t":"stat","time":185.2,"log":"frilens-20261213-081500",
 "bat":0.64,"chg":true,"temp":33.5,"therm":0,"free":5.21e9,"fps":29.8,
 "map":{"on":true,"n":2,"saved":184,"failed":0,"queue":1}}
```

| pole | zdroj |
|---|---|
| `log` | názov logu relácie (`SessionLogger.FilePath` bez prípony) |
| `bat`, `chg` | `SystemInfo.batteryLevel`, `SystemInfo.batteryStatus` (nabíja alebo plná) |
| `temp` | teplota batérie v °C, zvyškový intent `ACTION_BATTERY_CHANGED`, `temperature / 10` |
| `therm` | `PowerManager.getCurrentThermalStatus()` (Android 10+), 0 = v poriadku … 6 = vypína sa |
| `free` | voľné bajty v `Application.persistentDataPath` (`android.os.StatFs.getAvailableBytes`) |
| `fps` | počet snímok Unity za poslednú sekundu |
| `map` | z `MappingCapture`: `on`, číslo prechodu `n`, `saved`, `failed`, `queue` (dĺžka fronty zápisu) |

Pole, ktoré sa nedá zistiť (editor, starší Android), sa vynechá. Volania Androidu idú cez JNI
na hlavnom vlákne raz za sekundu. Starší monitor neznámy typ správy ignoruje, takže protokol
ostáva spätne kompatibilný.

`MappingCapture` dostane len verejné vlastnosti `FailedCount`, `QueueLength` a `PassNumber`.

## 2. Monitor: rozloženie v Rerune

### Karta „Skenovanie“ (predvolená)

```
┌──────────────────┬───────────────────────────┬──────────────────┐
│ 3D               │ PÔDORYS ZHORA             │ STAV             │
│ trasa, body      │ pokrytie: bunky 0,5 m     │──────────────────│
│ ARCore, telefón  │ trasa, snímky             │ KAMERA           │
│ s náhľadom,      │ telefón + kužeľ pohľadu   │──────────────────│
│ miesta snímok    │ mriežka 1 m               │ VAROVANIA        │
└──────────────────┴───────────────────────────┴──────────────────┘
```

**Pôdorys** (`plan/…`, Spatial2DView) nahrádza obrázok pokrytia:

- bunky pokrytia ako polopriehľadné štvorce (`Boxes2D`) v metroch; farba podľa počtu smerov,
  z ktorých bunku kamera videla: 1 červená, 2 žltá, 3 a viac zelená,
- trasa (`LineStrips2D`), body snímok, aktuálna poloha telefónu a kužeľ pohľadu ±21°,
- mriežka po 1 m cez oblasť, ktorú pokrytie zaberá,
- súradnice: x = x ARCore, y = −z ARCore, takže smer +Z je na obrazovke hore.

**Stav** (`status`, TextDocument v Markdowne) sa obnovuje raz za sekundu:

```
MAPUJE · prechod 2 · 03:12
snímky      184 uložených · 0 zlyhaných · 1 čaká
pokrytie    62 % zelených · 21 % žltých · 17 % červených (z videných buniek)
dráha       38,4 m
sledovanie  Tracking · posledná strata pred 1:05 (1,6 s)
kábel       ok
telefón     batéria 64 % (nabíja) · 33,5 °C · 4,9 GB voľných · 30 fps
pohyb       otáčanie 22 °/s (snímky do 30) · ostrosť 45
```

Keď mapovanie nebeží, prvý riadok je `NEMAPUJE` a čísla prechodu ostávajú z posledného.

### Karta „Telefón“

Šesť grafov v čase (`TimeSeriesView`): batéria (%), teplota (°C), voľné miesto (GB), fps,
uhlová rýchlosť (°/s, s čiarou 30 °/s) a ostrosť náhľadu.

### Nahrávky

Pri prvej správe `stat` s novým `log` monitor začne **novú nahrávku** v Rerune a nový súbor
`logs/monitor-<log>.rrd`. Po reštarte appky sa tak časy neprekrývajú a nahrávka sa dá priradiť
k logu z telefónu. Pred prvou správou `stat` ide všetko do nahrávky `monitor-<čas>.rrd` ako
doteraz.

### Nové varovania

| varovanie | kedy |
|---|---|
| batéria | pod 15 % a nenabíja sa |
| teplota | tepelný stav ≥ 3 (vážny) |
| miesto | pod 1 GB voľných |
| zápis nestíha | fronta snímok nad 10 |
| zlyhané snímky | `failed` stúplo oproti poslednej správe |

Každé sa hlási raz pri prekročení a znova až po návrate pod hranicu.

## 3. Súhrny prechodov

Monitor rozpozná začiatok a koniec prechodu podľa `map.on` v správe `stat` (a čísla `n`).
Na konci prechodu zapíše do `Documents\Robin\unity\frilens\logs`:

- `<log>-map<n>-monitor.md`: čitateľný súhrn,
- `<log>-map<n>-monitor.json`: tie isté čísla,
- riadok do `prechody.csv` (hlavička sa zapíše, ak súbor neexistuje).

| stĺpec | význam |
|---|---|
| `log`, `prechod`, `zaciatok`, `trvanie_s` | ktorý prechod; začiatok je čas telefónu v s |
| `snimky`, `zlyhane` | z appky (posledný `stat` prechodu) |
| `draha_m` | súčet krokov medzi pózami pri sledovaní, bez skokov nad 1 m |
| `bunky`, `zelene_pct`, `zlte_pct`, `cervene_pct` | pokrytie buniek videných v tomto prechode |
| `straty`, `naslepo_s`, `skoky` | počet strát sledovania, ich súčet a počet skokov |
| `rozmazane`, `rychle_otacanie` | počet varovaní |
| `kabel_s` | koľko sekúnd monitor nemal z telefónu dáta |
| `bateria_zac`, `bateria_kon`, `teplota_max`, `miesto_kon_gb`, `fps_median` | telefón |

Pokrytie v súhrne je za daný prechod. Pôdorys počas relácie zobrazuje pokrytie všetkých
prechodov naraz, lebo druhý prechod sa porovnáva s mapou z prvého.

Ak monitor počas prechodu stratil spojenie, súhrn sa aj tak zapíše pri ďalšom `stat` s
`map.on = false` a `kabel_s` ukáže, že pokrytie a dráha môžu byť neúplné. Ak sa telefón
k monitoru do konca behu nevráti, zapíše sa pri ukončení monitora (Ctrl+C).

## Overenie

- `frilens_monitor.py --selftest`: varovania zo `stat`, rozpoznanie začiatku a konca prechodu,
  súhrn a riadok v CSV (aj nový súbor), štatistika pokrytia, nová nahrávka pri novom `log`.
- `demo` posiela aj `stat` s dvomi prechodmi a jednou nízkou batériou, takže sa nové GUI dá
  pozrieť naživo bez telefónu.
- C#: kompilácia, skúška v editore proti monitoru (príde `stat` bez batérie a teploty).
- Na telefóne: ranný domáci test.

## Mimo tohto návrhu

- vyhodnotenie mapy a lokalizácie v Rerune (mapa, nájdené a nenájdené snímky, chyby farbou),
- pokrytie ako podlaha v 3D,
- udalosti z logu telefónu (`map-start`, `tracking-lost`) v monitore.
