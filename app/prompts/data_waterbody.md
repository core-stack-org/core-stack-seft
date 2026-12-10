# CoRE Stack waterbody data: field guide

## Global conventions
- A waterbody is one surface water body detected by CoRE Stack's remote sensing method: a tank, pond,
  check dam, percolation tank or a widening on a stream. Its id is `UID` (also `wb_id`, e.g. "4264259").
- One record holds three layers that must not be mixed up:
  1. the remotely sensed water spread, year by year (`area_*`, `k_*`, `kr_*`, `krz_*`);
  2. the zone of influence (ZOI) around it and the cropping inside that zone (`zoi*`, the cropped-area
     arrays, `cropping_intensity`);
  3. the government census record it was matched to, where one exists (census ids, ownership, cost,
     depth, beneficiaries). Layer 3 is an administrative claim, not a measurement.
- Agricultural years: the per-year keys are named by the year pair, `17-18` = June 2017 to May 2018,
  through `25-26`. The `years` array holds the same span as single years ("2017" ... "2025") and every
  array beside it is index-aligned to it: index i belongs to years[i].
- Seasons: k = kharif (monsoon, ~Jun-Oct), r = rabi (winter, ~Nov-Mar), z = zaid (summer, ~Apr-May).
- Areas are hectares (ha), distances and radii metres (m), coordinates decimal degrees.
- Census fields arrive as strings ("10.0", "2017.0"), and are "" or null where not reported and "NA"
  on every census field when the waterbody matched no census record at all. Numbers in them must be
  parsed before use. The sensed layers (1 and 2) are proper numbers.
- Ignore the shapefile-truncated duplicate keys: 10-character stubs such as `water_bo_1`, `max_depth_`,
  `latitude_d`, `storage_ca`, `ref_sele_1`. They are null leftovers of the DBF column limit; the
  full-length name beside each one (`max_depth_water_body_fully_filled`, `latitude_dec`, ...) is the
  real field.

## Identity and location
- UID / wb_id: the waterbody id. Pass UID to the waterbody routes.
- census_id / unique_id: the government census code (e.g. "1/11/009/000196/000073/001"), the key that
  joins to the census attributes below. Both hold the same value.
- mws_uid_list: pipe-separated micro-watershed ids the waterbody touches (e.g.
  "12_317826|12_332197|12_316678"). The first/home one is where its hydrology is read from; the
  micro-watershed field guide describes that data.
- latitude_dec / longitude_dec: census coordinates (degrees). centre: [lon, lat] of the sensed shape.
  bbox: [min_lon, min_lat, max_lon, max_lat].
- basin / basin_id_list / basin_name / sub_basin_name: river basin it drains to (e.g. "lower_ganga",
  "2A", "Ganga Basin", "Gandak and others"). ba_id: internal basin code.
- State Name / District Name / Block/Tehsil Name / Village Name: the census record's own admin names,
  in capitals. village_name / covering_village_names: comma-separated names of the villages the sensed
  shape falls in. intersecting_villages: the same list as a JSON array string;
  intersecting_villages_count: how many. A waterbody spanning several villages has no single owner
  village, which matters for who can maintain it.
- rural_or_urban, town_municipalty_name, ward_name, khasra_number: census locality details.

## Size and setting
- area_ored: the waterbody's maximum sensed surface area across all years (ha). This is its headline
  size. total_area: the same figure for the record as stored; fragments_area_ha sums the fragments
  merged into it.
- category_ha / category_sq_m: census size class ("0.5 and above", "5000 and above").
- max_stream_order: Strahler order of the largest stream at the waterbody (1 = headwater rivulet,
  higher = bigger channel). on_drainage_line / on_stream: whether it sits on a mapped drainage line.
  An on-stream structure intercepts flow; an off-stream one depends on local runoff.
- max_catchment_area: the catchment draining into it (ha). Compared with area_ored it says whether the
  structure is large or small for the water it receives.
- waterbody_type / waterbody_type_name: the sensed type ("river", "tank", ...).
  ref_water_body_type_id_name: the census type (e.g. "Water consv schemes/percolation tanks/check-dams").
  water_body_nature_name: "Man-made" or natural. manmade_water_body_type_name: construction
  ("Masonary", "Earthen").
- river_objectid, rip_code, canal_code, project_name, river_asset_loaded, canal_asset_loaded,
  village_asset_loaded: which reference layers were available when the record was built; the
  `*_loaded` flags are provenance, not findings about the waterbody.

## Water spread, year by year (the sensed signal)
- area_<yy-yy>: surface water extent in that agricultural year (ha), e.g. area_23-24.
- k_<yy-yy>: % of the waterbody's maximum extent (area_ored) holding water in kharif.
- kr_<yy-yy>: % still holding water through kharif AND rabi.
- krz_<yy-yy>: % still holding water through kharif, rabi AND zaid, i.e. year round.
- Read them together: k is how well it fills, kr how well it holds into the winter crop, krz whether
  it survives the summer. k high with krz near 0 is a structure that fills and empties: good for
  kharif protection and recharge, no summer water. A low k in one year is usually a poor monsoon, so
  check the micro-watershed's rainfall and drought data before blaming the structure.
- A krz of 0 in a single year (as in krz_22-23) means it dried out that summer, not that data is
  missing. Missing values have already been replaced with null.

## Zone of influence (ZOI) and its cropping
- zoi / zoi_wb: radius of the zone of influence around the waterbody (m). Both hold the same value.
- zoi_area: area of that zone (ha). This is the command area the waterbody plausibly serves, a
  buffer, not a surveyed command area.
- total_cropable_area_ever_hydroyear_2017_2025: area inside the ZOI cropped at least once over
  2017-2025 (ha). The denominator for the cropping arrays.
- All arrays below are index-aligned to `years` and are areas in hectares inside the ZOI:
  - single_kharif_cropped_area: cropped in kharif only.
  - single_non_kharif_cropped_area: cropped in one season that is not kharif (rabi or zaid only).
  - single_cropped_area: the two above added together.
  - doubly_cropped_area: two crops in the year.
  - triply_cropped_area: three crops in the year.
- cropping_intensity: crops per year averaged over the cropped ZOI (ratio, roughly 1 to 3; 1.69 means
  mostly single- with some double-cropping). It is a continuous mean, not the 1/2/3 class code used
  in some micro-watershed datasets.
- The useful read is the trend: double- and triple-cropped area rising while the waterbody's kr/krz
  hold up suggests the structure is supporting rabi irrigation. Rising cropping with falling krz
  suggests the extra crop is coming from groundwater instead; check the micro-watershed's groundwater
  data before concluding.

## Census and scheme attributes (where a census record matched)
- Use, ownership, management: ref_water_body_in_use_id_name (in use, "True"/"False"),
  ref_reason_water_body_in_use_id1_name (primary use, e.g. "Irrigation"),
  reason_water_body_in_use_name2 / _name3 (further uses), water_body_ownership_name
  (e.g. "State WRD/State Irrigation", Panchayat, private), ref_selection_id_wua_exists_name and
  number_of_wua_formed / extent_of_area_covered_by_wua (water user association),
  ref_selection_id_dip_sip_exists_name (detailed/scheme irrigation plan).
- Physical and storage: water_spread_area_of_water_body (ha as reported),
  max_depth_water_body_fully_filled (m), storage_capacity_water_body_original / _present,
  nature_of_storage, filled_up_storage_name / filled_up_storage_space_name,
  water_body_loc_name (setting, e.g. "Flood prone").
- Irrigation and benefit: cca_water_body (culturable command area), ipc_water_body (irrigation
  potential created), irrigation_potential_revived, no_people_benefited_by_water_body,
  no_villages_benefited, no_town_cities_benefited,
  si_no_of_water_body_within_village_town (serial number within the village).
- Condition: ref_selection_id_water_body_encroached_name, ref_selection_id_encroachment_assessed_name,
  area_encroached_percentage / area_encro,
  ref_water_body_under_repair_renovation_restoration_id_name.
- Works and money: construcion_year (note the misspelled key), construction_cost, estimated_cost,
  renovation_year, renovation_cost, targeted_completion_year, target_potential_revival,
  scheme_inclusion_year, scheme_under_revival_is_done, scheme_status_reason_name.
- ismissing, layer, path, id: record bookkeeping, not findings.
- Treat this layer with care: it is a one-time survey, often years old, with blank and rounded
  entries, and a reported figure (cca, ipc, depth) can disagree with the sensed water spread. Where
  they disagree, the sensed series is the better evidence of what the waterbody actually does now.

## Known data-quality caveats
- Census match: when there is none, every census field reads "NA" and only the sensed layers are
  usable. Say so rather than reporting zeros.
- The sensed shape can merge or split real structures: fragments that share the same yearly series are
  merged into one waterbody, and fragments_area_ha beside area_ored shows when that happened.
- `zoi` is a fixed-radius buffer, so its cropping describes the neighbourhood, not a verified command
  area; a ZOI can overlap another waterbody's.
- Percentages (k, kr, krz) are shares of the waterbody's own maximum extent, so they cannot be
  compared across waterbodies as volumes; use area_ored alongside them.
