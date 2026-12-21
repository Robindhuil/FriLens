# Protokol merania na fakulte: break room a chodby

**Verzia:** 0.4.3-alpha · **Dátum:** 2026-12-21, meranie 2026-12-21 (logy `frilens-20261221-…`) · **Zariadenie:** Xiaomi
Redmi Note 10 Pro a GoPro HERO13 na spoločnom držiaku · **Stav:** namerané (9 prechodov: break room, chodba A a B po troch), vyhodnocuje sa

Prvé mapovanie na fakulte s tou istou výbavou ako doma
([predbežné výsledky](2026-12-12-predbezne-vysledky-mapovania.md)). Odpovedá na dve otázky:

1. Ako často a ako presne sa telefón nájde v mape z **jediného** prechodu? Raz v priestore
   s množstvom textúry (break room), raz v holých, opakujúcich sa chodbách.
2. Pomôže mapa **spojená z dvoch** prechodov toho istého priestoru?

## Prečo s lacnou výbavou

Laserový skener ani lepší telefón zatiaľ k dispozícii nie sú. Redmi Note 10 Pro je starší
telefón s poškodenou šošovkou hlavnej kamery a GoPro sa doma ukázala ako rovnocenná telefónu,
nie lepšia. Výsledok je preto **spodná hranica**: čo zvládne najslabšia zostava. Ten istý pokus
sa neskôr zopakuje so skenerom a lepším telefónom. Rozdiel ukáže, o koľko percent výbava pomôže
a či vôbec. Preto sa tu zapisuje viac, než by stačilo na jedno meranie: opakovanie musí ísť
rovnakou trasou cez rovnaké kontrolné body.

Nie je to skúška áno/nie. Na porovnanie slúžia čísla z obývačky:

| | tá istá relácia | iná relácia |
|---|---|---|
| lokalizovaných, mapa z telefónu | 91 % | 86 % |
| chyba alebo zvyšok po fite (medián) | 5,4 cm, 0,87° | 5,1 cm, 0,93° |
| lokalizovaných, mapa z GoPro | | 83 % (5,2 cm, 0,95°) |

Break room by mal vyjsť podobne ako obývačka. Chodby vyjdú horšie a o to v pokuse ide: o koľko.

## Usporiadanie

Dve lokality, v každej tri prechody, spolu šesť. **Všetky tri prechody v lokalite sú rovnaké**:
rovnaká trasa, rovnaký štart, `map` aj GoPro zapnuté. Každý prechod je teda zároveň mapou aj
dotazom a o úlohách sa rozhodne až pri vyhodnotení.

**Tri prechody jednej lokality idú v jednej relácii ARCore**, bez reštartu appky, teda `map1`,
`map2` a `map3` pod jedným logom. Dôvody:

- Všetky prechody sú v tých istých súradniciach. Lokalizácia sa preto porovnáva s pózou ARCore
  priamo, v cm a °, a nie len po fite kurzu a posunu.
- Spojiť dva prechody znamená len zlúčiť ich snímky do jedného priečinka. Prechody z rôznych
  relácií by sa museli najprv zarovnať.
- Kontrolné body z rôznych prechodov sa dajú porovnať priamo.

Riziko je teplo. Za tri prechody telefón mapuje okolo 10 minút. Doma prechod s GoPro po 210 s
klesol na 3–7 fps, pravdepodobne tepelným škrtením MIUI (karta v Backlogu). Ranný beh pritom
zvládol dva prechody v jednej relácii bez poklesu. Na to je pravidlo prehriatia nižšie.

Medzi lokalitami sa appka ukončí a spustí znova.

## Kontrolné body

ARCore nie je nezávislá pravda: doma mal mierku mimo o −2,7 %. V každej lokalite sa preto
vyberú **3–4 kontrolné body** na pevných prvkoch, ktoré tam budú aj o mesiace. Hodí sa roh
zárubne, päta stĺpa alebo kríženie škár dlažby. Maliarska páska poslúži na zajtra, ale pri
opakovaní už na mieste nebude.

- Každý bod odfotiť tak, aby sa dal znova nájsť, a zakresliť ho do pôdorysu.
- Pásmom zmerať vzdialenosti medzi bodmi. V chodbe treba aspoň jednu dvojicu 10–20 m od seba.
- Pri prechode sa na každom bode zastaví. Postaviť sa nad bod, stlačiť `Mark` a pomaly otočiť
  telefón asi o 20° doľava a doprava, aby vznikli 2–3 snímky. Snímka vzniká až po pohybe
  o 30 cm alebo 10°, takže zo státia bez otočenia by žiadna nebola. Číslo, ktoré `Mark`
  ukáže na tlačidle, zapísať do hárku. `map` aj `Mark` sú od 0.4.3 pri pravom okraji
  obrazovky.

Čo body dajú:

- **opakovateľnosť**: rozptyl polohy toho istého bodu v troch prechodoch v cm, z lokalizácie aj
  z ARCore,
- **mierku**: vzdialenosť bodov v mape proti pásmu, v %,
- **porovnanie bod po bode** pri opakovaní so skenerom.

Ak v break roome ešte visia zamerané značky `M1` a `M2`, sú to kontrolné body so známou polohou
v modeli budovy. Zapísať, či tam sú.

## Trasa

Chodiť pomaly, otáčať pod 30 °/s (monitor varuje). Telefón drží na výšku, GoPro na ležato, ako
doma.

- **Break room:** po obvode ako obývačka a na konci späť na štart.
- **Chodba:** úsek **tam aj späť** v každom prechode. Chodba z opačného smeru dáva úplne iné
  snímky a mapa z jedného smeru by dotaz z druhého nenašla. Telefón držať ako pri navigácii,
  v smere chôdze.
- **Prechod najviac ~3 minúty.** V chodbe to pri pomalej chôdzi a zastávkach na bodoch dáva úsek
  okolo 30–40 m.

V opakujúcej sa chodbe nie je najväčšie riziko, že sa telefón nenájde. Horšie je, keď sa
**s istotou nájde na zlom mieste**, posunutý o jedny dvere. Preto zapísať rozostup dverí
(pásmom alebo z pôdorysu). Pri vyhodnotení sa hľadajú chyby práve tejto veľkosti.

## Pred odchodom

- **Build 0.4.3-alpha v telefóne.** Priečinok `Documents\Robin\unity\frilens\0.4.3-alpha` ešte
  neexistuje, build teda spravený nie je. Treba spustiť `FriLens > Build Android 0.4.3-alpha`,
  APK nahrať cez `adb push` do `/sdcard/FriLens-instalacia/` a nainštalovať zo správcu súborov.
  Bez tejto verzie sa hodiny logov pri zaseknutí appky posúvajú voči GoPro. Verziu overiť na HUD.
- **Generálka doma, 5 minút:** jeden krátky prechod s GoPro. Overí build, monitor, GoPro aj
  opravu hodín: v `poses.csv` nesmú byť medzery presne 333,3 ms.
- **Miesto:**
  - telefón aspoň 3 GB voľných (monitor varuje pod 1 GB), staré prechody stiahnuť a zmazať,
  - karta GoPro aspoň 16 GB: video berie asi 13,5 GB na 30 minút a šesť prechodov dá okolo 10 GB,
  - notebook aspoň 30 GB na videá, snímky a neskôr mapy.
- Nabíjačka notebooku a predlžovačka. Notebook cez káble napája aj telefón a GoPro.
- Držiak, oba dátové káble, pásmo (čo najdlhšie), druhý telefón na fotky bodov, pôdorys
  poschodia, vytlačený hárok alebo papier a pero.
- Ísť, keď je na chodbách málo ľudí. Snímky s ľuďmi ostávajú lokálne.

## Na mieste

Najprv break room. Je ľahší, takže chyba v postupe sa ukáže skoro. Potom chodba.

### Príprava lokality, asi 15 minút

1. Vybrať, odfotiť a zmerať kontrolné body. V chodbe zapísať rozostup dverí.
2. Zapnúť GoPro a spustiť `frilens_monitor.py live --gopro`. V stave musí byť
   „GoPro: pripravená“.
3. Spustiť FriLens a počkať na `Tracking`. Od tejto chvíle appku nevypínať a kameru nezakrývať,
   kým nie sú hotové všetky tri prechody.

### Prechod, trikrát

1. Postaviť sa na štart, ktorým je prvý kontrolný bod. Zapnúť `map`, počkať na
   „GoPro nahráva, kývni“ a kývnuť.
2. Prejsť trasu so zastávkou a `Mark` na každom kontrolnom bode.
3. Vrátiť sa na štart, kývnuť a vypnúť `map`.
4. Počkať na „GoPro: prechod N stiahnutý“ a zapísať riadok do hárku.
5. V súhrne monitora skontrolovať snímky, pokrytie, skoky, fps a teplotu.

**Pravidlo prehriatia.** Keď monitor hlási prehrievanie alebo fps klesne pod ~15:

1. prechod dokončiť,
2. appku zavrieť a telefón nechať 10 minút chladnúť bez kábla,
3. zvyšné prechody spraviť v novej relácii a zapísať to do hárku. Vyhodnotia sa ako iná
   relácia.

**Strata sledovania.** Do 0.4.2 appka po 25 s bez sledovania prepla do náhľadu; 0.4.3 to
opravuje. Ak sa to aj tak stane, ide o chybu buildu: prechod zopakovať a zapísať to.

**Po lokalite** zavrieť appku, spustiť `tools\pull-logs.ps1` a skontrolovať, že sú na notebooku
všetky `mapN` aj ich `gopro\`.

### Ak ostane čas

V tomto poradí:

1. **Break room v novej relácii**, ideálne o hodinu neskôr. Jeden prechod ukáže, či sa telefón
   nájde v ranných mapách aj ako „iný deň“.
2. **Podobná chodba**, napríklad o poschodie vyššie, jeden prechod. Hľadá sa v mape prvej
   chodby. Správne je, že sa nenájde. Ak sa nájde s istotou, chodby sa zamieňajú.

## Hárok

**Lokality**

| lokalita | kde presne | rozostup dverí | značky `M1`, `M2` na mieste | svetlo |
|---|---|---|---|---|
| break room | | — | | |
| chodba | | | — | |

**Kontrolné body**

| bod | lokalita | čo to je | foto | vzdialenosť pásmom |
|---|---|---|---|---|
| K1 | | | | K1–K2: |
| K2 | | | | K2–K3: |
| K3 | | | | K3–K4: |
| K4 | | | | K1–K4: |
| K5 | | | | K5–K6: |
| K6 | | | | K6–K7: |
| K7 | | | | K7–K8: |
| K8 | | | | K5–K8: |

**Prechody**

| lokalita | log a prechod | začiatok | trvanie | ľudia okolo | `Mark` na bodoch | poznámky |
|---|---|---|---|---|---|---|
| break room | `map1` | | | | | |
| break room | `map2` | | | | | |
| break room | `map3` | | | | | |
| chodba | `map1` | | | | | |
| chodba | `map2` | | | | | |
| chodba | `map3` | | | | | |
| | | | | | | |
| | | | | | | |

## Vyhodnotenie doma

Pre každý prechod sa spustí `frilens_gopro.py` (snímky z GoPro) a `build` z telefónu aj
z GoPro. **Dotaz je vždy telefón**, lebo appka beží na telefóne. GoPro je len druhý zdroj mapy.

V každej lokalite a pre každý zdroj mapy, zápis „mapa → dotaz“:

| porovnanie | dvojice | čo meria |
|---|---|---|
| jedna mapa | 1 → 2, 1 → 3, 2 → 1, 2 → 3, 3 → 1, 3 → 2 | nájdenie po jednom prechode |
| spojená mapa | 1+2 → 3, 1+3 → 2, 2+3 → 1 | čo pridá druhý prechod |

Rozhoduje porovnanie na **rovnakom dotaze**: napríklad dotaz 3 v mape 1, v mape 2 a v mape 1+2.
Mení sa len mapa, takže rozdiel spôsobila ona, a nie iné svetlo alebo iná chôdza v dotaze.

**Čísla:**

- lokalizovaných v %,
- chyba voči ARCore, medián a 90. percentil, v cm a °,
- rozptyl polohy na kontrolných bodoch,
- mierka proti pásmu,
- počet chýb veľkých ako rozostup dverí.

**Spojená mapa:** `frilens_map.py build <prechod A> <prechod B>`. Prechody spojí obraz, nie
ARCore, takže môžu byť aj z rôznych relácií. Na fakulte 2026-12-21 skončil každý prechod
v inej relácii (prehriatie, reštarty appky), preto sa iné spojenie ani nedá použiť.

**Poradie výpočtu.** Doma trval `build` 17–22 minút na ~300 snímok a `localize` okolo 7 minút.

1. Mapy z telefónu z jedného prechodu: 6 máp a 12 lokalizácií, asi 3,5 hodiny.
2. Spojené mapy z telefónu: 6 máp s dvojnásobkom snímok a 6 lokalizácií, asi 5 hodín.
3. Mapy z GoPro z jedného prechodu, cez noc.
4. Spojené mapy z GoPro, len ak GoPro v bode 3 vyjde lepšie než telefón.

Výsledky pôjdu do nového dokumentu výsledkov v `docs/`. Čo nevyjde podľa očakávania, pôjde do
`docs/findings/`.

## Pre opakovanie s lepšou výbavou

Spolu s dátami uložiť:

- fotky a miery kontrolných bodov,
- trasu zakreslenú v pôdoryse,
- hárok,
- verziu appky,
- nastavenia GoPro: monitor ich nastavuje sám na Pro, PAL, 2,7K 4:3, 100 fps, Linear,
  HyperSmooth Off.

V deň opakovania spraviť aj **jeden prechod starou zostavou**, teda Note 10 Pro. Za mesiace sa
zmení výzdoba, nábytok aj svetlo. Jeden prechod starou zostavou v ten istý deň oddelí zmenu
prostredia od zmeny výbavy.

## Súvisiace

- [Návrh domáceho testu mapovania](2026-12-12-navrh-domaceho-testu-mapovania.md): mapovací režim,
  `build`, `localize` a kritériá, s ktorými sa porovnáva.
- [Predbežné výsledky mapovania](2026-12-12-predbezne-vysledky-mapovania.md): čísla z obývačky
  vrátane porovnania máp z GoPro a z telefónu.
- [Návrh GoPro ako druhej kamery](2026-12-13-navrh-gopro.md): kývnutie, zhoda času, výber snímok.
- [ADR 012 — Poloha z obrazu namiesto značiek](decisions/012-poloha-z-obrazu-namiesto-znaciek.md)
- [`tools/mapping`](../tools/mapping/README.md): príkazy monitora, mapy a GoPro.
