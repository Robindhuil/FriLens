# Návrh: domáci test mapovania a lokalizácie z obrazu

**Verzia:** 0.3.2-alpha · **Dátum:** 2026-12-12 · **Stav:** návrh schválený, implementácia
nezačatá

Rozhodnutie, prečo sa značky nahrádzajú polohou z obrazu, je v
[ADR 012](decisions/012-poloha-z-obrazu-namiesto-znaciek.md). Tento dokument opisuje test, ktorý
má doma dokázať, že celý reťazec funguje, aby sa fakulta potom dala nasnímať naostro, bez úprav
na mieste.

## Čo má test dokázať

Výstup semestra 1 je návrh lokalizácie z obrazu a dôkaz, že sa dá zrealizovať. Domáci test je
ten dôkaz. Odpovedá áno alebo nie na štyri otázky:

1. Telefón a notebook sa spoja káblom a Rerun ukazuje skenovanie naživo.
2. Jeden prechod priestorom dá použiteľnú mapu.
3. Druhý, nezávislý prechod sa v tej mape nájde, aj v iný deň.
4. Celé to ide bez ručných zásahov.

**Nasadenie mapy na steny modelu sa doma netestuje**, byt model nemá. Nevadí to: nasadenie je
výpočet nad nahranými dátami. Na fakulte stačí dobre nasnímať a nasadenie sa dolaďuje doma,
bez ďalšej cesty. Domáci test preto overuje hlavne to, že **zber dát je spoľahlivý a úplný**.

## Predpoklady

- Telefón s ARCore. Xiaomi 11T Pro ho nemá; ktorý telefón to bude, je otvorené
  ([ADR 011](decisions/011-vymena-testovacieho-telefonu.md)). Návrh od modelu nezávisí.
  Na domáci test stačí, že telefón trackuje; prijatie podľa ADR 011 treba až pred fakultou.
- Notebook pripravený skriptom `tools/mapping/setup.ps1` (overené 2026-12-12: PyTorch 2.11
  s CUDA 12.8 na RTX 3060, hloc 1.5, pycolmap 4.2.1 bez CUDA, Rerun 0.46.1).
- Kábel, ktorý prenáša dáta.

## Rozhodnutia z návrhu

| otázka | rozhodnutie | prečo |
|---|---|---|
| čo vidieť naživo | kontrola pokrytia: trasa, body ARCore, pokrytie, náhľad, varovania | mapa z hloc sa počíta minúty; na mieste stačí vedieť, kde chýbajú zábery |
| lokalizácia druhého prechodu | offline na notebooku po prechode | dokazuje presnosť; lokalizácia naživo do telefónu je ďalší krok, nie dôkaz |
| referencia | jedna relácia ARCore a k tomu prechod v iný deň | tak sa bude pracovať aj na fakulte: zmapovať raz, lokalizovať inokedy |
| zdroj snímok | mapovací režim vo FriLens | najlepšie snímky a tá istá appka doma aj na fakulte |
| video bez ARCore | nie, čaká sa na telefón s ARCore | mapa bez metrov a bez živej trasy nič nedokazuje o reťazci, ktorý pôjde na fakultu |

Zvažovaná bola aj nahrávka relácie ARCore (`rec` z 0.3.2) ako zdroj snímok. Snímky z mp4 sú
stlačené a v nízkom rozlíšení a pózy sa z nahrávky na PC priamo nevytiahnu.

## Architektúra

```
TELEFÓN (FriLens, mapovací režim)            NOTEBOOK
┌──────────────────────────────┐   USB kábel  ┌──────────────────────────┐
│ ARCore: póza, body, obraz    │  adb reverse │ frilens_monitor.py       │
│  │                           │ ───────────► │  → Rerun Viewer naživo   │
│  ├─► MappingCapture          │  náhľad,     │    (trasa, body, pokrytie│
│  │    JPEG + póza do telefónu│  póza, stav  │     náhľad, varovania)   │
│  └─► MonitorLink ────────────┘              │                          │
└──────────────────────────────┘              │ pull-logs.ps1 → snímky   │
                                              │ frilens_map.py           │
                                              │  build    → mapa + správa│
                                              │  localize → úspešnosť, cm│
                                              └──────────────────────────┘
```

| časť | kde | úloha |
|---|---|---|
| `MappingCapture` | Unity, nová | ukladá snímky s pózou do telefónu |
| `MonitorLink` | Unity, nová | posiela stav na notebook cez TCP |
| `frilens_monitor.py` | `tools/mapping` | nastaví `adb reverse`, kreslí do Rerunu; prehrá aj staré logy |
| `frilens_map.py` | `tools/mapping` | `build` spočíta mapu, `localize` nájde v nej iný prechod |

**Zber nezávisí od kábla.** `MappingCapture` ukladá do telefónu stále; `MonitorLink` je len
pohľad. Keď nikto nepočúva alebo sa kábel vytrhne, link potichu skúša znova a snímky pribúdajú
ďalej.

Mimo tohto testu: export pôdorysu a stien z modelu (treba až na fakulte), nasadenie mapy na
steny, lokalizácia naživo do telefónu.

## Dáta v telefóne

```
frilens-20261215-183000.csv          ← bežný log, ako doteraz
frilens-20261215-183000-map1/        ← prvý prechod
  frames.csv
  00000.jpg 00001.jpg …
frilens-20261215-183000-map2/        ← druhý prechod v tej istej relácii
```

**Prechod je jeden priečinok.** Každé zapnutie a vypnutie mapovacieho režimu v jednej relácii
ARCore dá ďalší `mapN`, všetky v tých istých súradniciach. Či je prechod mapa alebo test, sa
určí až na notebooku.

**`frames.csv`**, jeden riadok na snímku:

```
idx,time_s,file,tracking,px,py,pz,qx,qy,qz,qw,fx,fy,cx,cy,w,h,ang_speed_dps
```

Póza je surová z Unity (ľavotočivá sústava, Y hore). Prevod do COLMAPu robí Python, nie
telefón. Intrinziky sú tie, ktoré ARCore hlási pre obraz na CPU.

**Snímka** je JPEG s kvalitou 90 v najväčšom rozlíšení obrazu na CPU, ktoré ARCore ponúka,
najviac 1920×1080. Kóduje sa mimo hlavného vlákna. Ak zmena konfigurácie kamery preruší
sledovanie, ako pri `rec`, mapovací režim sa zapína pred začiatkom prechodu. Póza a obraz musia
pochádzať z toho istého snímku ARCore. Ak sa to nedá zaručiť, zapíše sa ich časový rozdiel
a overí sa v prvom behu.

**Kedy sa snímka urobí:** po posune o **30 cm** alebo otočení o **10°** od poslednej snímky.
Pri otáčaní rýchlejšom než **60°/s** sa snímka odloží, kým sa pohyb nespomalí. Rozmazané zábery
tak vôbec nevzniknú. Rozhodovanie je čistá funkcia overená editorovým overovačom, rovnako ako
`AlignmentMathVerifier`.

Byt dá pár stoviek snímok, okolo 100 – 200 MB. Podlažie fakulty môže dať tisíce snímok
a jednotky GB.

`pull-logs.ps1` sa rozšíri o priečinky `-mapN`.

## Spojenie s notebookom

TCP na `127.0.0.1:47800` v telefóne, presmerované na notebook cez `adb reverse tcp:47800
tcp:47800`. Monitor presmerovanie nastaví sám pri štarte.

Každá správa je jeden riadok JSON. Ak nesie binárne dáta, hlavička uvádza ich dĺžku a dáta
nasledujú hneď za riadkom.

| správa | ako často | obsah |
|---|---|---|
| `pose` | 10 Hz | čas, póza, stav sledovania, uhlová rýchlosť |
| `snap` | pri každej snímke | index a póza snímky; z nich monitor počíta pokrytie |
| `img` | 2 Hz | náhľad JPEG so šírkou 320 px |
| `points` | 1 Hz | body ARCore ako `float32 xyz` |

## Monitor

Monitor počas chôdze hovorí, kde chýbajú zábery a kedy sa niečo pokazilo. Kvalitu mapy nemeria;
to robí `build`.

**Pohľady v Rerune:**

- **3D:** trasa telefónu, telefón ako kamera s náhľadom, body ARCore, značky na miestach snímok.
- **Pokrytie zhora:** mriežka 0,5 m. Zorné pole každej snímky (2D výsek, dosah 4 m) sa premietne
  do mriežky a bunka si zapamätá, z ktorého z 8 smerov (po 45°) ju kamera videla. Farba je počet
  rôznych smerov: **1 červená, 2 žltá, 3 a viac zelená.** Meria sa, čo bolo vidieť a z koľkých
  uhlov, nie kde sa stálo, lebo práve to potrebuje triangulácia mapy. Doma lúče nezastaví stena,
  dosah 4 m je hrubá náhrada; na fakulte ich bude orezávať stena z modelu.
- **Náhľad kamery** a **čísla:** počet snímok, prejdená dráha, čas.
- **Časová os:** všetko na čase telefónu, dá sa vrátiť späť.

**Varovania** idú do zoznamu správ aj farebne na časovú os:

| varovanie | kedy |
|---|---|
| strata sledovania | stav ARCore nie je `Tracking` |
| skok | póza sa medzi dvomi správami `pose` posunie o viac než 0,3 m |
| rýchle otáčanie | nad 60°/s dlhšie než 1 s; snímky sa vtedy odkladajú |
| rozmazanie | ostrosť náhľadu (rozptyl laplaciánu) pod prahom; prah sa nastaví podľa prvého behu |
| kábel | 2 s neprišla žiadna správa |

**Prehrávanie:** `frilens_monitor.py replay <log.csv>` vykreslí zo starého logu trasu, skoky
a straty. Snímky a pokrytie staré logy nemajú. Monitor sa tak dá písať a overiť na októbrových
behoch z `Documents\Robin\unity\frilens\logs` skôr, než bude hotová appka.

**Záznam:** monitor ukladá prechod aj do súboru `.rrd`, ktorý sa dá otvoriť znova.

scrcpy ostáva samostatným oknom.

## Mapa: `frilens_map.py build`

1. Načíta `frames.csv` a prevedie pózy z Unity do COLMAPu. Intrinziky z ARCore sú štart; COLMAP
   ich doladí aj so skreslením.
2. **Páry snímok** z dvoch zdrojov: 20 najbližších podľa pózy z ARCore a 10 najpodobnejších podľa
   obsahu (NetVLAD), aby sa našli aj miesta, kam sa prechod vrátil.
3. Body na snímkach nájde SuperPoint, spáruje LightGlue na grafickej karte, mapu poskladá COLMAP.
4. **Plné SfM, nie triangulácia s pevnými pózami ARCore.** SfM opraví drift ARCore počas
   prechodu; pevné pózy by ho do mapy zapiekli. Hotová mapa sa potom podobnosťou (posun,
   otočenie, mierka) nasadí na pózy z ARCore, takže je v metroch a v súradniciach relácie.

**Správa** (Markdown a JSON vedľa mapy):

- počet snímok a koľko z nich sa do mapy zaradilo,
- počet 3D bodov a priemerná reprojekčná chyba,
- **na koľko kusov sa mapa rozpadla**; správne je jeden,
- odchýlka SfM od ARCore po nasadení (medián, maximum); je to zároveň drift ARCore počas
  prechodu,
- čas výpočtu,
- pôdorys s dierami: miesta, kde snímky sú, ale do mapy sa nezaradili,
- `.rrd` s mračnom bodov a kamerami.

**Mierka sa doma neoveruje.** Mapa preberá mierku ARCore aj s jeho −2 až −3 %. O mierke sa
rozhodne na fakulte podľa ADR 012.

## Lokalizácia: `frilens_map.py localize <mapa> <prechod>`

Každá snímka prechodu sa hľadá v mape: 10 kandidátov z NetVLAD, párovanie LightGlue, póza cez
PnP s RANSACom. Snímka je **lokalizovaná**, keď PnP prejde s aspoň **50 inliermi**. Prah sa po
prvom behu môže posunúť; rozdelenie inlierov sa preto vypisuje celé.

**Tá istá relácia:** mapa je v súradniciach relácie, takže póza z ARCore je referencia priamo.
Chyba sa hlási v cm a °, ako medián a 90. percentil. Obsahuje aj drift ARCore medzi prechodmi,
ktorý je v byte malý.

**Iný deň:** iná relácia má iné súradnice. Medzi ňou a mapou sa robustne (RANSAC) nafituje
transformácia so štyrmi stupňami voľnosti, posun `xyz` a kurz; zvislicu majú obe spoločnú
z gravitácie. Hlásia sa zvyšky po fite a úspešnosť. Zvyšky merajú, **ako konzistentne sa snímky
nachádzajú**, nie absolútnu presnosť.

## Protokol

**Deň 1, jedna relácia ARCore**

1. Spustiť monitor, pripojiť telefón, v FriLens počkať na `Tracking`.
2. **`map1`, mapovanie:** celý byt pomaly, každú miestnosť po obvode, na konci sa vrátiť na
   štart. Ísť, kým nie je pokrytie zelené. Odhad 5 – 10 min.
3. **`map2`, test:** bez reštartu appky inou trasou a opačným smerom, 2 – 3 min.
4. `pull-logs.ps1`, `build map1`, `localize map1 map2`.

**Deň 2 alebo večer pri umelom svetle, nová relácia**

1. `map1` tohto behu je len test, asi 3 min, lokalizuje sa voči mape z dňa 1.
2. Raz počas prechodu zakryť kameru na 15 s. Monitor musí zahlásiť stratu alebo skok
   a lokalizácia po odkrytí musí znova fungovať. Je to prípad, pri ktorom ARCore na fakulte
   uskočil o 13 – 36 m.

## Kritériá

| čo | áno, keď |
|---|---|
| monitor | beží celý prechod; po vytrhnutí kábla zber pokračuje a monitor sa znova pripojí |
| `build` | ≥ 90 % snímok v mape, mapa v jednom kuse, reprojekčná chyba < 1,5 px, výpočet do 30 min |
| `localize`, tá istá relácia | ≥ 90 % lokalizovaných; medián ≤ 10 cm a 1°; 90. percentil ≤ 25 cm a 3° |
| `localize`, iný deň | ≥ 70 % lokalizovaných; medián zvyškov ≤ 15 cm a 1,5° |
| po zakrytí kamery | lokalizovaná najneskôr tretia snímka po odkrytí |

Nesplnená hranica neznamená automaticky koniec. Výsledok ide do `docs/findings/` a rozoberie sa.
Prvé, čo sa skúša pri neúspechu: hustejšie snímkovanie (15 cm / 5°), viac párov, mapovanie pri
viacerých svetlách.

## Poradie práce

Každý krok sa dá overiť sám:

1. **Monitor a prehratie októbrových logov.** Bez telefónu.
2. **`MappingCapture` a `MonitorLink` vo FriLens**, s editorovým overovačom snímkovania.
   Na telefóne až s telefónom s ARCore.
3. **`frilens_map.py`** s `--selftest`. Na skutočných dátach až s telefónom s ARCore.
4. **Domáci test** podľa protokolu.

Kým nebude telefón s ARCore, výpočet mapy sa overuje len `--selftest` na umelých dátach. Prvý
beh na skutočných snímkach bude súčasťou domáceho testu.

## Kontroly kódu

- `frilens_map.py --selftest`, ako `frilens_eval.py`: prevod Unity → COLMAP tam a späť;
  umelé pózy so známou podobnosťou musia vrátiť tú podobnosť; fit so štyrmi stupňami voľnosti
  musí vrátiť známu transformáciu aj s odľahlými bodmi.
- Editorový overovač logiky snímkovania (30 cm / 10° / 60°/s).
- Monitor sa overí prehratím októbrových logov.

## Súvisiace

- [ADR 012 — Poloha z obrazu namiesto značiek](decisions/012-poloha-z-obrazu-namiesto-znaciek.md)
- [ADR 011 — Výmena testovacieho telefónu](decisions/011-vymena-testovacieho-telefonu.md)
- [Návrh lokalizácie bez značiek](2026-10-02-navrh-lokalizacie-bez-znaciek.md): ako hierarchická
  lokalizácia funguje a riziká na FRI.
- [`tools/mapping`](../tools/mapping/README.md): príprava notebooku.
