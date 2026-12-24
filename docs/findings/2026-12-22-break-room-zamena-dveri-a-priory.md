# Break room: rovnaké dvere prehnú mapu, polohy ARCore ako priors ju narovnajú

Stav: príčina nájdená v noci na 2026-12-22, oprava zapracovaná do `frilens_map.py` a overená celou
frontou v noci na 2026-12-23. Prechody sú z 2026-12-21.
Karta: „SfM s pózami ARCore ako priorom (rýchlosť a mierka pre fakultu)“.

## Čo vyšlo z prvej nočnej fronty, pred opravou

Všetky tri mapy break roomu (commit e58f731) majú kus mimo ARCore o metre. Doma to bolo 3–5 cm.

| mapa | snímok v mape | kusov | odchýlka SfM od ARCore, medián / 90. percentil |
|---|---|---|---|
| P1 `123845-map1` | 98 % | 2 | 203 cm / 441 cm |
| P2 `124634-map1` | 95 % | 2 | 119 cm / 690 cm |
| P3 `131232-map1` | 93 % | 2 | 170 cm / 506 cm |

Lokalizácia nájde 84–93 % snímok, ale medián po fite kurzu a posunu je 0.3–3.7 m.

## Prečo

Prekladanie mapy P2 na ARCore po 30-sekundových oknách: od 0 do 180 s a od 293 do 319 s sedí
na 3–7 cm pri mierke 1.00, medzi tým sa rozpadá (mierka 0.2–0.7, kurz skáče o desiatky stupňov).
P1 je rozpadnutá takmer celá, P3 v strede.

Dve príčiny, obe v predsieni pred break roomom:

1. **Rovnaké dvere.** Presklené dvojkrídlové dvere s papierom na skle sú tam dvakrát, 9 m od seba.
   NetVLAD ich dá do páru, LightGlue v nich nájde 75–97 zhôd, COLMAP ich prijme a položí obe
   miesta na seba (v mape P2 sú 0.5–1.5 m od seba, podľa ARCore 9 m). V mape P2 je takých párov 67.
2. **Biele kachličky a prázdne steny.** Pravidelná mriežka obkladu, modrý koberec, hladké steny.
   Aj keď sa vyhodia vzdialené páry, úsek 190–295 s sa sám nezloží správne.

Samotný break room (prútené kreslá, sklo, rastliny) sa skladá dobre.

## Pokusy na P2 (z hotových features a zhôd, bez nového výpočtu siete)

| | pôvodná | páry do 3 m podľa ARCore | páry do 3 m + polohy ARCore ako priors (σ 0.3 m) |
|---|---|---|---|
| odchýlka od ARCore, medián | 119 cm | 8.4 cm | 10.5 cm |
| odchýlka od ARCore, 90. percentil | 690 cm | 458 cm | 29 cm |
| mierka voči ARCore | 0.92 | 1.17 | 1.00 |
| otočenie obrazu mimo osi | 1.2° | – | 0.3° |
| čas skladania | – | 18 min | 20 min |

Priors idú cez `pycolmap.PosePrior` (CARTESIAN, kovariancia σ²·I) do databázy a
`IncrementalPipelineOptions.use_prior_position = True`, bez robustnej straty na prioroch.
Mapa tak vyjde rovno v metroch a osiach ARCore.

Lokalizácia iných prechodov v mape P2:

| dotaz | mapa | lokalizovaných | medián po fite | 90. percentil | chyba > 1 m |
|---|---|---|---|---|---|
| P3 | pôvodná | 89 % | 33.5 cm, 1.47° | 827 cm | 26.4 % |
| P3 | priors | 89 % | **11.1 cm, 0.96°** | 27.5 cm | 2.7 % |
| P1 | pôvodná | 87 % | 43.4 cm, 1.77° | 866 cm | 23.8 % |
| P1 | priors | 87 % | **11.4 cm, 0.96°** | 29.0 cm | 4.0 % |

S priormi obe lokalizácie prešli limitom pre inú reláciu (≤ 15 cm a 1.5°).

## Čo z toho plynie

- Pre `build` jedného prechodu: páry obmedziť vzdialenosťou podľa ARCore a polohy ARCore dať
  ako priors. Úsek 94–136 s v P2 je aj potom mimo o 0.6–1 m, treba ho ešte pozrieť.
- Pre spojenú mapu priors z rôznych relácií priamo nejdú, každá má iný počiatok. Zapracované je
  jednoduchšie riešenie: priors dostane len prvý prechod a páry medzi prechodmi sa neobmedzujú.
  Výsledok preto závisí od toho, ktorý prechod je prvý (pozri nižšie).
- Rovnaké dvere zmätú aj hľadanie polohy v appke: 75–97 zhôd je nad hranicou 50. Z chýb nad 3 m
  zostalo aj s priormi 0.7–0.9 %. Appka ich musí odfiltrovať spojitosťou s ARCore (skok
  o rozstup dverí pri plynulom pohybe telefónu nie je skutočný).
- Hodnota medzi ARCore a mapou v predsieni (15–30 cm) je zmes chyby ARCore a SfM. Nezávislá
  kontrola sú kontrolné body (Mark), na ich vyhodnotenie ešte nie je kód.

## Overenie celou frontou (noc na 2026-12-23)

24 krokov, 18:27 až 6:09, bez pádu. Hranice: v mape aspoň 90 % snímok, jeden kus, lokalizácia
iného prechodu aspoň 70 % snímok s mediánom do 15 cm a 1.5°.

### Mapy

| mapa | snímok v mape | kusov | odchýlka od ARCore, medián / 90. percentil | mierka | čas |
|---|---|---|---|---|---|
| telefón P1 | 58 % | 5 | 171 / 334 cm | 0.826 | 24 min |
| telefón P2 | 95 % | 1 | 8.7 / 19.0 cm | 1.000 | 32 min |
| telefón P3 | 93 % | 2 | 97 / 318 cm | 0.905 | 23 min |
| GoPro P1 | 99.6 % | 1 | 7.7 / 15.7 cm | 0.999 | 29 min |
| GoPro P2 | 100 % | 2 | 6.2 / 10.9 cm | 1.001 | 43 min |
| GoPro P3 | 100 % | 2 | 7.1 / 13.4 cm | 1.000 | 25 min |
| telefón P1+P2 | 94 % | 2 | 61 / 369 cm | 1.052 | 148 min |
| telefón P1+P3 | 92 % | 2 | 30 / 415 cm | 0.990 | 78 min |
| telefón P2+P3 | 99.6 % | 1 | 6.2 / 13.0 cm | 1.000 | 107 min |

Pri spojených mapách je odchýlka meraná na prvom prechode. Druhý kus v GoPro P2 a P3 je navyše,
hlavná mapa obsahuje všetky snímky.

### Lokalizácia telefónu v mape

| dotaz | mapa | lokalizovaných | medián po fite | 90. percentil | chyba > 1 m | medián pred opravou |
|---|---|---|---|---|---|---|
| P2 | telefón P1 | 59 % | 95.6 cm, 1.00° | 564 cm | 45.1 % | 236.6 cm |
| P3 | telefón P1 | 48 % | 101.2 cm, 1.01° | 260 cm | 51.3 % | 366.1 cm |
| P1 | telefón P2 | 87 % | **10.8 cm, 0.94°** | 21 cm | 4.0 % | 43.4 cm |
| P3 | telefón P2 | 89 % | **9.4 cm, 1.01°** | 20 cm | 2.4 % | 33.5 cm |
| P1 | telefón P3 | 84 % | 58.8 cm, 1.03° | 349 cm | 28.7 % | 164.5 cm |
| P2 | telefón P3 | 87 % | 51.1 cm, 0.96° | 418 cm | 22.9 % | 141.3 cm |
| P2 | GoPro P1 | 96 % | **7.4 cm, 0.72°** | 13 cm | 1.1 % | – |
| P3 | GoPro P1 | 96 % | **10.0 cm, 0.75°** | 18 cm | 0.7 % | – |
| P1 | GoPro P2 | 93 % | **9.4 cm, 0.86°** | 21 cm | 0.6 % | – |
| P3 | GoPro P2 | 97 % | **7.9 cm, 0.70°** | 14 cm | 0.4 % | – |
| P1 | GoPro P3 | 92 % | **10.7 cm, 0.93°** | 23 cm | 0.6 % | – |
| P2 | GoPro P3 | 96 % | **6.5 cm, 0.85°** | 14 cm | 0.6 % | – |
| P3 | telefón P1+P2 | 90 % | 30.7 cm, 2.02° | 411 cm | 25.8 % | 66.8 cm |
| P2 | telefón P1+P3 | 90 % | **9.8 cm, 1.00°** | 430 cm | 20.2 % | 157.8 cm |
| P1 | telefón P2+P3 | 95 % | **8.9 cm, 0.51°** | 22 cm | 0.8 % | nedostavaná |

Tučné splnili hranice. P2 v mape P1+P3 ich splnil mediánom, ale pätina nájdených snímok je
o viac ako meter vedľa, takže tá mapa použiteľná nie je. GoPro mapy starým kódom postavené neboli,
podiel opravy a podiel kamery na ich výsledku sa preto oddeliť nedá.

### Čo z overenia plynie

- **Mapa z GoPro vyšla vo všetkých troch prechodoch, z telefónu v jednom z troch.** Doma rozdiel
  nebol. Pravdepodobný dôvod je širší záber v predsieni s hladkými stenami, samostatne zmeraný nie je.
- **Dobrý prvý prechod nesie spojenú mapu.** P2+P3 zložila správne aj P3, ktorý sám nevyšiel.
  Obe mapy začaté prechodom P1 majú 90. percentil okolo 4 m.
- **Prechody P1 a P3 sú v poriadku.** V mape P2 sedia na 10 cm, chyba vzniká až pri skladaní.
- **Prečo sa P1 skladá zle aj s opravou, zatiaľ nevieme.** V najväčšom kuse je 92 z 315 snímok
  o viac ako meter mimo svojho prioru, po súvislých úsekoch, väčšinou o 4.5 až 7.5 m.
- **Otočenie obrazu GoPro je 5.1–6.1° mimo osi** pri všetkých troch mapách (hranica 5°). Zhoda medzi
  prechodmi ukazuje skôr na náklon v držiaku než na chybu mapy, neoverené.
- Spojené mapy trvali 78–148 min, hranica je 60 min.

Skripty pokusov boli v dočasnom priečinku session, nie v repe.
