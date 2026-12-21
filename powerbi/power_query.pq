// =====================================================================
// Power Query (M language) queries for the dashboard
// For each block: Home > New Source > Blank Query > Advanced Editor,
// paste the code and rename the query to the name given.
// =====================================================================


// ---------------------------------------------------------------------
// 1) Parameter  ->  name: GitHubRepo
// Home > Manage Parameters > New Parameter
//   Type: Text | Current value: ValentimPiazera/portugal-real-estate-powerbi
// (or paste the line below into a blank query named GitHubRepo)
// ---------------------------------------------------------------------
"ValentimPiazera/portugal-real-estate-powerbi" meta [IsParameterQuery = true, Type = "Text", IsParameterQueryRequired = true]


// ---------------------------------------------------------------------
// 2) Function  ->  name: fnReadGold
// Reads a CSV from the repository's data/gold folder and applies the types.
//
// Why RelativePath? The Power BI service can only schedule a refresh when the
// base URL of Web.Contents is fixed. The part that varies (repository and
// file) goes in RelativePath.
//
// Why "en-US"? The CSVs use a dot as the decimal mark. On a Windows set to a
// locale with comma decimals, 2223.53 would otherwise become 222353.
// ---------------------------------------------------------------------
(file as text, types as list) as table =>
let
    Binary = Web.Contents(
        "https://raw.githubusercontent.com",
        [RelativePath = GitHubRepo & "/main/data/gold/" & file]
    ),
    Csv = Csv.Document(Binary, [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    WithHeaders = Table.PromoteHeaders(Csv, [PromoteAllScalars = true]),
    // Only types the columns that exist: the dataset may not have all of them
    PresentTypes = List.Select(types, each Table.HasColumns(WithHeaders, _{0})),
    Typed = Table.TransformColumnTypes(WithHeaders, PresentTypes, "en-US")
in
    Typed


// ---------------------------------------------------------------------
// 3) Query  ->  name: fListings   (listings from the latest collection)
// To count properties, filter likely_copy = FALSE (likely copies of another listing).
// copy_type: between_sources (two portals) or within_source (a repost or another unit).
// built_area_m2 / price_m2_built: gross area (walls included), empty when missing or
// implausible. Closer to INE's definition than area_m2, the living area.
// ---------------------------------------------------------------------
let
    Source = fnReadGold("listings_current.csv", {
        {"collection_date", type date},
        {"listing_id", type text},
        {"price", type number},
        {"area_m2", type number},
        {"price_m2", type number},
        {"property_type", type text},
        {"region", type text},
        {"district", type text},
        {"municipality", type text},
        {"parish", type text},
        {"bedrooms", Int64.Type},
        {"bathrooms", Int64.Type},
        {"construction_year", Int64.Type},
        {"energy_certificate", type text},
        {"publish_date", type date},
        {"latitude", type number},
        {"longitude", type number},
        {"inferred_source", type text},
        {"possible_duplicate", type logical},
        {"likely_copy", type logical},
        {"copy_type", type text},
        {"built_area_m2", type number},
        {"price_m2_built", type number}
    }),
    // Columns added after the first collections stay empty until the pipeline writes them
    Added = List.Accumulate(
        {"built_area_m2", "price_m2_built"}, Source,
        (t, c) => if Table.HasColumns(t, c) then t else Table.AddColumn(t, c, each null, type number)
    )
in
    Added


// ---------------------------------------------------------------------
// 3b) Query  ->  name: dMunicipality   (one row per municipality, with INE's sale price)
// Median price per m2 of the homes actually sold in the last 12 months, from INE
// (Statistics Portugal, CC BY 4.0). ine_period says which quarter it refers to.
// Linked to fListings and fHistory by municipality. map_x and map_y place each one on
// the dot map (km, from the official boundaries; the islands are moved into boxes).
// ---------------------------------------------------------------------
let
    Columns = {
        {"municipality", type text},
        {"district", type text},
        {"region", type text},
        {"ine_code", type text},
        {"ine_sold_price_m2", type number},
        {"ine_period", type text},
        {"map_x", type number},
        {"map_y", type number}
    },
    // Before the first pipeline run with INE the file does not exist yet: the table
    // stays empty instead of breaking the refresh of the whole report
    Source = try fnReadGold("municipalities.csv", Columns)
        otherwise #table(List.Transform(Columns, each _{0}), {})
in
    Source


// ---------------------------------------------------------------------
// 3c) Query  ->  name: dMapOutline   (points that draw the coast and the district limits)
// Built by scripts/build_map_files.py from the official boundaries (CAOP 2025, DGT,
// CC BY 4.0). Drawn under the dot map of the Asking vs sold page; no relationships.
// ---------------------------------------------------------------------
let
    Columns = {
        {"point_id", Int64.Type},
        {"layer", type text},
        {"map_x", type number},
        {"map_y", type number}
    },
    // A static file of the repository (not written by the pipeline), so it is read
    // from reference/ and not through fnReadGold. Empty if the file does not exist yet.
    Source = try
        let
            Binary = Web.Contents(
                "https://raw.githubusercontent.com",
                [RelativePath = GitHubRepo & "/main/reference/map_outline.csv"]
            ),
            Csv = Csv.Document(Binary, [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
            WithHeaders = Table.PromoteHeaders(Csv, [PromoteAllScalars = true])
        in
            Table.TransformColumnTypes(WithHeaders, Columns, "en-US")
        otherwise #table(List.Transform(Columns, each _{0}), {})
in
    Source


// ---------------------------------------------------------------------
// 4) Query  ->  name: fHistory
// One row per collection x region x district x municipality x type x source. Copies are left
// out, except in the *_with_copies columns, which are the ones to compare sources with.
// It is the only long-term history: do not delete the CSV from the repository.
// ---------------------------------------------------------------------
let
    Source = fnReadGold("weekly_history.csv", {
        {"collection_date", type date},
        {"region", type text},
        {"district", type text},
        {"municipality", type text},
        {"property_type", type text},
        {"inferred_source", type text},
        {"n_listings", Int64.Type},
        {"sum_price", type number},
        {"sum_area", type number},
        {"median_price", type number},
        {"median_price_m2", type number},
        {"n_with_copies", Int64.Type},
        {"sum_price_with_copies", type number},
        {"sum_area_with_copies", type number},
        {"median_price_m2_with_copies", type number}
    })
in
    Source


// ---------------------------------------------------------------------
// 5) Query  ->  name: fPublications
// Listings per publication week. Only source A has dates: do not present this
// as the market total. The latest week is usually incomplete.
// ---------------------------------------------------------------------
let
    Source = fnReadGold("weekly_publications.csv", {
        {"publication_week", type date},
        {"region", type text},
        {"district", type text},
        {"property_type", type text},
        {"n_listings", Int64.Type},
        {"median_price_m2", type number}
    })
in
    Source


// ---------------------------------------------------------------------
// 6) Query  ->  name: fQuality   (how many rows each cleaning step removed)
// The columns depend on the rules in config.yaml, so they are not typed one
// by one: every column except collection_date becomes a whole number.
// ---------------------------------------------------------------------
let
    Source = fnReadGold("quality_log.csv", {{"collection_date", type date}}),
    Counts = List.RemoveItems(Table.ColumnNames(Source), {"collection_date"}),
    Typed = Table.TransformColumnTypes(Source, List.Transform(Counts, each {_, Int64.Type}), "en-US"),
    // Steps added after the first collections count 0 until the pipeline writes them
    Added = List.Accumulate(
        {"invalidated_built_area_m2"}, Typed,
        (t, c) => if Table.HasColumns(t, c) then t else Table.AddColumn(t, c, each 0, Int64.Type)
    )
in
    Added


// ---------------------------------------------------------------------
// 7) Query  ->  name: Metadata   (for the "Last update" card)
// ---------------------------------------------------------------------
let
    Source = fnReadGold("metadata.csv", {
        {"dataset", type text},
        {"last_collection", type date},
        {"last_check_utc", type datetime},
        {"n_current_listings", Int64.Type},
        {"n_collections_in_history", Int64.Type},
        {"share_source_a", type number}
    })
in
    Source
