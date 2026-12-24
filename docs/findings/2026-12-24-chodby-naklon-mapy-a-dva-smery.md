# Chodby: mapa sa nasadí naklonená a cesta tam a späť sa niekedy nespojí

Stav: mapy z noci na 2026-12-24, príčiny zmerané ráno, náklon aj stratené kusy opravené v `frilens_map.py`
ten istý deň. Mapy sa nepočítali nanovo, len sa znova nasadili (`place`) a prešli lokalizáciou.
Prechody sú z 2026-12-21, obe chodby majú asi 55 m a v každom prechode sa šlo viackrát tam a späť.
Nadväzuje na [break room](2026-12-22-break-room-zamena-dveri-a-priory.md).

## Čo sa pustilo

Šesť máp z GoPro a dvanásť lokalizácií telefónu, vždy v mape z iného prechodu tej istej chodby.
18 krokov, 1:59 až 9:31, bez pádu. Hranice nesplnila žiadna mapa ani lokalizácia.

ARCore v chodbách skákal: A1 2×, A3 4×, B2 3×, B3 3×, najviac o 19 m. A2 a B1 sú bez skokov.
`frilens_map.py` preto prechod v mieste skoku delí na úseky a polohy ARCore dá ako priors len
z najdlhšieho. Skok vo vnútri prechodu mapu nerozdelil ani v jednom prípade.

## Mapy

| mapa | snímok v mape | kusov nad 5 snímok | náklon nasadenej mapy | odchýlka od ARCore po oprave náklonu, medián / 90. percentil | čas |
|---|---|---|---|---|---|
| A1 `132243-map1` | 99.8 % | 1 | 5.1° | 14.7 / 40 cm | 37 min |
| A2 `133142-map1` | 99.8 % | 1 | 36.6° | 25.9 / 37 cm | 36 min |
| A3 `144057-map2` | 99 % | 1 | 44.4° | rozpadnutá | 52 min |
| B1 `134548-map1` | 52 % | 2 | 6.7° | 18.3 / 29 cm | 33 min |
| B2 `140754-map1` | 53 % | 2 | 5.0° | 14.6 / 27 cm | 38 min |
| B3 `142213-map2` | 99 % | 1 | 39.6° | 35.6 / 130 cm | 50 min |

Odchýlka je z najdlhšieho úseku bez skoku. Reprojekčná chyba je všade 1.40–1.43 px.

## Prečo reporty z noci ukazovali uhly až 50°

`finish_build` nasadzoval mapu na ARCore podľa polôh kamery (Umeyama). V rovnej chodbe ležia polohy
takmer na priamke a otočenie okolo nej z nich určiť nejde. Mapa je zložená správne, len bola
nasadená naklonená okolo osi chodby. V break roome je náklon 0.1–0.3°, tam sa chodilo do plochy.

Náklon sa dá určiť z natočení kamery: ARCore pozná zvislicu a skoky ju nemenia. Po takom prepočte
uhlová chyba klesne z 4.6–50° na 0.6–1.6°, čo je úroveň break roomu. Mapy ani lokalizácie netreba
počítať nanovo, stačí prepočítať nasadenie.

## Prečo je v mapách B1 a B2 len polovica snímok

COLMAP obe zložil na dva kusy a nástroj si nechával len najväčší. Kusy sú presne podľa smeru chôdze:
v jednom sa kamera pozerá jedným smerom chodby, v druhom opačným. Tam a späť vidno iné veci
a pri otočke na konci sa kusy nespojili.

| mapa | kus 1 | kus 2 | spolu |
|---|---|---|---|
| B1 | 283 | 275 | 538 z 541 |
| B2 | 318 | 276 | 593 z 597 |

Druhý kus je v poriadku, voči ARCore má medián 26 cm (B1) a 16 cm (B2). Telefón sa preto v týchto
mapách v noci našiel len v polovici prípadov, 50–53 %.

## Lokalizácia po oprave, po úsekoch bez skoku

| dotaz | mapa | lokalizovaných | medián | 90. percentil | chyba > 1 m | medián v oknách 10 m |
|---|---|---|---|---|---|---|
| A2 | A1 | 99 % | 18.1 cm, 0.66° | 40 cm | 0 % | 4.7 cm |
| A3 | A1 | 98 % | 35.2 cm, 0.82° | 97 cm | 9 % | 5.1 cm |
| A1 | A2 | 99 % | 20.2 cm, 0.61° | 48 cm | 0 % | 6.1 cm |
| A3 | A2 | 98 % | 28.7 cm, 0.71° | 94 cm | 9 % | 5.1 cm |
| A1 | A3 | 86 % | 130 cm, 1.41° | 48 m | 57 % | 28 cm |
| A2 | A3 | 89 % | 121 cm, 1.33° | 10 m | 55 % | 23 cm |
| B2 | B1, 2 kusy | 98 % (v noci 50 %) | 32.1 cm, 0.90° | 125 cm | 16 % | 5.7 cm |
| B3 | B1, 2 kusy | 98 % (v noci 51 %) | 46.0 cm, 1.30° | 240 cm | 27 % | 6.4 cm |
| B1 | B2, 2 kusy | 97 % (v noci 53 %) | 37.9 cm, 1.06° | 99 cm | 10 % | 6.5 cm |
| B3 | B2, 2 kusy | 98 % (v noci 51 %) | 34.6 cm, 1.28° | 170 cm | 18 % | 6.3 cm |
| B1 | B3 | 96 % | 40.5 cm, 1.60° | 148 cm | 24 % | 5.7 cm |
| B2 | B3 | 96 % | 35.0 cm, 0.93° | 85 cm | 2 % | 5.1 cm |

Úseky kratšie než 25 lokalizovaných snímok sú vynechané. Posledný stĺpec je zvyšok po vlastnom fite
v každom okne s 10 m chôdze, teda chyba bez pomalého driftu.

**Správy nástroja ukazujú horšie čísla**, lebo `localize` fituje celý prechod naraz a skok ARCore
v dotaze sa doň započíta. Najhoršie je to pri A3 v mapách A1 a A2: 4.3 a 4.8 m, 35°, hoci po úsekoch
je to 29–35 cm a 0.7–0.8°. Čísla v tabuľke sú preto počítané mimo nástroja.

## Dva kusy držia pri sebe len cez ARCore

Oba smery B1 a B2 sa teraz nájdu, no kusy sú voči sebe posunuté. V B1 majú spoločných 20 snímok
a ich polohy sa po nasadení rozchádzajú o 36 cm v mediáne, najviac o 51 cm. Podľa telefónu je
rozchod 45–112 cm, v tom je však aj drift ARCore medzi cestou tam a späť. Pri samostatnom fite má
každý kus 21–32 cm, okrem prechodu B3 v druhom smere (48–52 cm v oboch mapách, teda zrejme chyba ARCore
v B3, nie máp). Pri otočke na konci chodby by sa preto poloha v appke posunula asi o pol metra až meter.
Lepšie je kusy spojiť obrazom: B3 sa zložila na jeden kus.

## Čo z toho plynie

- **Lokálne je poloha v chodbe presná na 5–7 cm**, podobne ako v break roome. Platí pre päť máp zo šiestich.
- **Na celej dĺžke chodby je zvyšok 18–46 cm a hranicu 15 cm nesplní nič.** Je to zmes driftu ARCore
  a mapy. V chodbe B sa mapy medzi sebou po odčítaní mierky zhodujú na 2–3 cm, takže tam väčšinu
  zvyšku robí zrejme ARCore. V chodbe A sa A1 a A2 zhodujú na 16 cm.
- **Mierka sa medzi prechodmi líši o 1–2 %**, na 55 m je to 0.5 až 1 m. Ktorá je správna, sa z dát
  zistiť nedá. Treba pásmom alebo z modelu budovy zmerať dĺžku chodby.
- **A3 je nepoužiteľná**, vyše polovice nájdených snímok v nej skončí o viac ako meter vedľa. ARCore v tom prechode
  skočil štyrikrát, príčina rozpadu mapy zmeraná nie je. Samotné snímky sú v poriadku, v mapách
  A1 a A2 sa ich nájde 98 %.
- **Držiak GoPro je naklonený asi o 5°.** Z natočení vychádza 3.9–5.9° mimo osi vo všetkých deviatich
  mapách, hranica 5° v reporte preto pre GoPro nemá zmysel.

## Oprava v nástroji

1. Náklon mapy sa berie z natočení kamery (`level_pieces`), z polôh len kurz, posun a mierka.
   Kontrola na break roome: mapy sa posunuli v mediáne o 0.4–0.8 cm, teda oprava ich nezmenila.
2. Každý kus s aspoň 10 snímkami sa nasadí na ARCore zvlášť (`place_pieces`) a `localize` hľadá
   vo všetkých. V mape je potom 538 z 541 snímok (B1) a 593 z 597 (B2).
3. `frilens_map.py place <mapa>` nasadí hotovú mapu znova. Lokalizácia po ňom použije uložené páry
   a trvá asi minútu a pol.

## Čo ostáva

- `localize` vyhodnotiť po úsekoch bez skoku ARCore, aby správy sedeli s tabuľkou vyššie.
- Kusy tam a späť spojiť obrazom, nie cez ARCore.
- Zistiť, prečo sa rozpadla A3.
- Dĺžku oboch chodieb zmerať nezávisle od ARCore.

Pôvodné správy z noci sú v priečinku logov v `zaloha-pred-opravou-naklonu-20261224`. Skripty
vyhodnotenia po úsekoch boli v dočasnom priečinku session, nie v repe.
