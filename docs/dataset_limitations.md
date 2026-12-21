# Real Estate Listings in Portugal: issues, quirks and limitations

A reference guide to avoid wrong conclusions from this dataset. Every number comes from profiling version 173 of the dataset, downloaded on 2026-12-20.

## Dataset card

| Item | Value |
|---|---|
| Dataset | Real Estate Listings in Portugal (`luvathoms/portugal-real-estate-2024`) |
| Author | Thomas Gaehtgens (Kaggle) |
| File | `portugal_listinigs.csv` (the typo is in the original name) |
| Size profiled | 198,224 rows, 23 columns |
| Update frequency | Weekly, according to the author. On 2026-12-20 the page said "updated 12 hours ago", and the newest listing was from 2026-12-19 (Saturday evening) |
| Origin | Listings collected from several Portuguese real estate websites (which ones is not stated) |
| License | MIT, according to the dataset page (checked on 2026-12-20). See the caveat in section 9 |

## The 9 rules never to break

1. **These are asking prices, not sale prices.** Never call them "market value" or compare them directly with Statistics Portugal (INE), which uses transaction values and the gross private area (walls included), larger than the living area used here.
2. **Count properties without the copies.** For any count, filter `likely_copy = FALSE`: about 22% of residential listings look like copies of another one.
3. **Do not mix sources A and B without checking the effect.** Within the same region, source A has a price/m² 20% to 30% higher than source B.
4. **Listing volume is not market size.** Regional coverage is very uneven: Viseu and Madeira are almost missing.
5. **Trends only within the same slice.** A shift in the mix of sources or regions creates a fake trend. Compare changes by source.
6. **Use the median, not the mean.** The raw data has prices up to €2 billion and the distribution is very skewed.
7. **Do not show small slices.** Below 30 listings, a median is not reliable, and 39% of the municipality × type combinations fall below that.
8. **Asking prices are not all recent.** The file keeps old listings. Among those with a date, 41% were published more than 12 months before the first collection.
9. **Correlation is not causation.** A better energy certificate goes along with a higher price, but also with newer buildings and pricier regions.

## 1. What the dataset measures (and what it does not)

- **Listings, not properties or transactions.** A property can appear on more than one portal, and the asking price is usually negotiated down.
- **Not a representative sample.** The content depends on which portals the author scrapes and how each one labels its listings.
- **It seems to accumulate listings over time.** The description mentioned more than 100k rows, another project cited about 135k, and today there are 198k. With no removal date, there is no way to know whether a listing is still active. **"Total listings" is not "stock for sale today".**
- **Only the current version is accessible.** Earlier versions could not be downloaded, so the past cannot be rebuilt. That is why this pipeline keeps its own history from the first collection onwards.

## 2. Two sources mixed together (A and B)

The dataset combines two data formats. The pipeline labels each row in the `inferred_source` column: **A** when `EnergyEfficiencyLevel` is filled, **B** when it is empty. This is an inference: the author does not document the sources.

| Column | Source A (129,977 rows) | Source B (68,247 rows) |
|---|---|---|
| `PublishDate` | 69% filled | **always empty** |
| `NumberOfBedrooms` | 72% | **always empty** |
| `TotalRooms` | 36% (median 4 for residential) | 70% (median 3 for residential) |
| `Floor` | **always empty** | 41% |
| `ConservationStatus`, `LotSize`, `NumberOfWC` | partly filled | **always empty** |
| `Garage`, `ElectricCarsCharging`, `EnergyEfficiencyLevel` | filled | **always empty** |

**Consequences:**
- **Different prices.** Median price/m² by source, within the same district:

  | District | Source A (€/m²) | Source B (€/m²) |
  |---|---|---|
  | Lisboa | 4,708 | 3,908 |
  | Porto | 3,373 | 2,582 |
  | Faro | 4,286 | 3,501 |
  | Braga | 2,008 | 1,682 |

  It is unknown whether the gap comes from each portal's audience or from a different definition of area.
- **Compare the sources with copies included,** as in the table above. Copies are dropped mostly from source B, so without them B only holds the listings that A does not have. In the history, use the `*_with_copies` columns to follow each source.
- **`TotalRooms` means different things.** In source A it looks like the total number of rooms (the living room counts). In source B it is the Portuguese typology, where the number after the T is the number of bedrooms (T2 = 2 bedrooms, T0 = studio); its distribution matches source A's bedrooms. That is why `bedrooms` comes from `NumberOfBedrooms` in source A and from `TotalRooms` in source B. Since the T typology is the standard convention in Portugal, this reading is safe.
- **Empty does not mean "no".** In source B, an empty `Garage` does not mean there is no garage: the source simply does not report it.

## 3. Duplicates

| Kind | Count | Handling |
|---|---|---|
| Exactly identical rows | 11,979 (6.0% of the raw data) | Removed |
| Likely the same listing in both sources (same price, location, type and area) | 19,057 copies (16% of the 120,029 clean residential listings) | Kept, `likely_copy` is true and `copy_type` is `between_sources` |
| Same values repeated within one source | 7,583 repeats (6%) | Kept, `likely_copy` is true and `copy_type` is `within_source` |

Of the 21,672 groups of repeated listings, 18,242 involve both sources: probably the same property advertised on two portals. When there is a copy, the pipeline keeps the source A version, which is more complete, and the most recent one when there are several.

**Limitation:** with no ID, the rule is approximate. Two identical flats in the same building, at the same price, become a "copy". The largest group has 129 apartments in Paranhos (Porto) with the same price and area, all from source A: they can be reposts or units of one development. If every repeat within a source were a separate property, there would be 100,972 unique listings instead of 93,389. The same property listed at slightly different prices on two portals is not detected.

## 4. Geographic coverage

- **Viseu is practically missing:** 78 listings, against 47,938 in Lisboa, and only 1 in the city of Viseu. It is a collection gap, not a picture of the market.
- **Madeira is almost missing:** 22 listings in Madeira and 57 in Porto Santo.
- **The Azores are unbalanced:** Santa Maria (278) has almost four times more listings than São Miguel (71), the main island.
- **Islands in place of districts.** The `District` column holds the island name (e.g. "Ilha da Madeira"). The pipeline adds a `region` column (Mainland, Azores, Madeira).
- **"Z - Fora de Portugal"** ("outside Portugal"): 44 listings (43 in Brazil and 1 in Dubai). Removed.
- **Ambiguous municipality names are already resolved,** e.g. "Lagoa (Algarve)" and "Lagoa (São Miguel)". No municipality name repeats across districts.

**Rule for maps:** always show the number of listings and highlight regions with poor coverage. An empty area on the map does not mean low prices or no market.

## 5. Column by column

### Price (`Price`)
- 467 rows have no price, and values range from €1 to €2 billion. Among residential listings, 19 are above €10 million.
- **Rentals mixed in:** 936 residential listings below €10k. Those below €5k have a median of €2,500, a typical monthly rent.
- The €10k cut also removes some genuinely cheap ruins in the interior. That is the cost of the rule.

### Areas (`LivingArea`, `TotalArea`, `BuiltArea`, `LotSize`)
- **`LivingArea` is the reference:** it is filled for almost every residential listing.
- **`TotalArea` may include the plot.** It equals the living area in only 42.5% of cases, is more than double in 10%, and more than 10 times larger in 2.7%. Example: a flat with 21,953 m² of total area and 42 m² of living area.
- **There are impossible areas:** 8 negative values in `TotalArea`, 4 in `BuiltArea`, and 264 residential listings with zero living area.
- The pipeline uses `LivingArea`, falls back to `TotalArea` when the first is missing or zero (259 cases), and drops areas outside 10 to 2,000 m².
- **`BuiltArea` is the gross area, filled for about half the listings.** Where both are given, it is 26% larger than the living area in the typical case (24% for apartments, 33% for houses). It is smaller than the living area in 2.4% of cases (impossible, since it includes the walls) and over 3 times larger in 2.1% (probably the plot). The pipeline keeps it as `built_area_m2` only between 1 and 3 times the living area, with its own `price_m2_built`.
- **The area decides the comparison with INE.** INE divides sale prices by the gross private area (measured to the outside of the walls, with enclosed balconies, cellars and attics). Dividing the same price by the smaller living area gives a higher price/m², so asking prices look higher than sale prices even when they are not. On the same listings, the median gap across municipalities is +18% on the living area and −12% on the built area. The portals' built area may include shared parts, so the true gap probably lies between the two: always show both.

### Bedrooms and bathrooms
- **Bedrooms:** the origin depends on the source (section 2). Zero bedrooms is valid (T0, a studio), and values above 20 become empty.
- **Bathrooms:** about 6.9k raw residential listings have 0 bathrooms, which is implausible for houses. There are also negative values (down to -13) and absurd ones (up to 3,020).
- **0 bathrooms is treated as "not reported".** In the first collection, 6,345 values became empty.
- `NumberOfWC` only exists in source A and should not be added to bathrooms without care.

### Construction year (`ConstructionYear`)
- Missing in 34% of the raw data and in 10% of the clean residential listings.
- **Suspicious spikes:** 1937 has 7,049 listings, against 118 in 1936 and 394 in 1938. The years 1950 and 1951 have 3,485 and 5,579, against 200 to 300 in the neighboring years. These are probably default values from some portal.
- **Do not read these years as construction booms.** To analyze age, use bands (before 1960, 1960 to 1990…) and keep 1937, 1950 and 1951 apart: they are 73% of the listings dated before 1960. The dashboard shows them as "Suspicious".

### Energy certificate (`EnergyCertificate`)
- **"NC" is the most common value:** 43% of the raw data and 20% of the unique clean residential listings. Its meaning is not documented: it could be "not certified", "exempt" or "not reported".
- **Treat NC as its own category,** never as the worst class.
- "No Certificate" (45 rows) is treated as NC, and "Not available" (18) becomes empty.
- **Sort the classes as A+, A, B, B-, C, D, E, F, G** in Power BI, not alphabetically.
- `EnergyEfficiencyLevel` is identical to `EnergyCertificate` whenever it exists. It is only useful to identify source A.

### Publish date (`PublishDate`)
- Empty in 55% of the raw data and in 100% of source B.
- Ranges from 2014 to December 2026, with almost nothing on weekends, which matches when portals publish.
- **The weekly publications table only shows source A.** Use it for the pace of new listings, never as the market total. The most recent week is usually incomplete.

### Other columns
- **`Floor`:** only in source B, empty in 86% of rows.
- **`ConservationStatus`:** only in source A, empty in 82% of rows.
- **`Elevator`:** almost always filled, but "False" may mean "not reported".
- **`Type`:** 21 types. The pipeline keeps only Apartment, House, Duplex and Studio. Land (42,872 listings) and commercial properties are left out, because their price/m² is not comparable.

## 6. Time and updates

- The project's time series starts at the first collection. There is no reliable history before that.
- **The row count does not measure the market.** Since it is unknown whether old listings leave the file, a growing row count does not mean a growing market.
- **If the file changes too much, the pipeline stops.** Since the last collection, a fall of more than 10% or a rise of more than 20%, in the total or in either source, fails the run before anything is written. So does a fall of more than 30% or a rise of more than 50% in a district or property type with at least 200 listings. Smaller or gradual changes still pass: watch `share_source_a` in `metadata.csv`, where a jump signals a change in the collection, not in the market.
- **If the author stops updating,** the pipeline keeps running, just without new data. The "last collection" card in the dashboard shows this.
- **The Kaggle metadata is out of date.** It declares coverage from 2018-08-04 to 2026-06-08, but the data has listings from 2014 to December 2026. Trust the data, not the card.

## 7. What the pipeline does with each issue

In the first collection, the 198,224 raw rows became 120,029 residential listings, or 93,389 without copies. Each collection records in `quality_log.csv` how many rows each step affected.

| Issue | Decision | Where |
|---|---|---|
| Exact copies | Removed | `cleaning.py` |
| Non-residential types | Removed | `config.yaml` → `keep_rows` |
| Outside Portugal | Removed | `config.yaml` → `exclude_rows` |
| Rentals mixed in | Minimum price of €10k | `config.yaml` → `bounds` |
| Absurd areas | Outside 10 to 2,000 m² is dropped | `config.yaml` → `bounds` |
| Absurd price/m² | Outside €100 to €30k/m² is dropped | `config.yaml` → `bounds` |
| Two sources | `inferred_source` column | `config.yaml` → `inferred_source` |
| Ambiguous `TotalRooms` | Bedrooms by source | `config.yaml` → `columns.bedrooms` |
| 0 bathrooms and absurd values | Become empty | `config.yaml` → `valid_ranges` |
| Built area below the living area or over 3 times it | Becomes empty | `config.yaml` → `built_area_ratio` |
| Likely copies, between sources or within one | Flagged, not removed | `possible_duplicate`, `likely_copy`, `copy_type` |
| Islands as districts | `region` column | `cleaning.py` |
| Construction year spikes | Own group in the dashboard, values kept in the data | `construction_period` in Power BI |
| "NC" energy certificate | **Not handled**, its own category | this document |

## 8. Checklist before publishing a chart

- [ ] Does the count exclude rows with `likely_copy = TRUE`?
- [ ] Does it show the median (or price/m² weighted by sums), not a simple mean?
- [ ] Is the number of listings shown, or are slices with fewer than 30 hidden?
- [ ] If it compares regions, is the coverage warning (Viseu, Madeira, Azores) visible?
- [ ] If it shows a trend, was the split by source checked?
- [ ] Does the text say "asking price" or "listed price", not "sale price"?
- [ ] If it uses construction year, is it in bands with the note about 1937 and 1950/51?
- [ ] If it compares with INE, does it show the gap on both the living and the built area?
- [ ] If it uses the energy certificate, is "NC" shown separately and are the classes in the right order?

## 9. Open questions

Four points still have no complete answer:

- **Does the MIT license actually cover the data?** The page declares MIT, but in October 2026 a user pointed out in the Discussion tab that the license text refers to "Software" and names other copyright holders, and asked whether the portals authorize the scraping. As of 2026-12-20 the author had not replied. For a non-commercial portfolio that credits the author, the risk is low. For commercial use, do not rely on the dataset without that answer.
- Which portals make up sources A and B? The page only says "publicly available real estate websites" in Portugal.
- What exactly does "NC" mean in the energy certificate?
- Do removed listings leave the file, or do they stay forever?
