# CoRE Stack micro-watershed (MWS) data: field guide

## Global conventions
- Each MWS is identified by `uid` (e.g. "12_313813"). The `mws` object holds one block per dataset.
- `time` arrays hold agricultural years (2017 = June 2017 to May 2018). Every other array in the
  same `annual` block is index-aligned to `time`. Index i of any series belongs to time[i].
- Seasons: kharif = monsoon crop season (~Jun-Oct), rabi = winter (~Nov-Mar), zaid = summer (~Apr-May).
- `area` is the MWS area in hectares (ha) unless stated otherwise. `*_units` blocks give the unit for
  each key. Prefer them when present.
- Sentinel -9999 means "no data". Never treat it as a real value.
- Land-cover transition keys are named `<from>_to_<to>_area` (ha). `x_to_x` (e.g. farm_to_farm) is
  area that did NOT change.
- A dataset that is absent has no record for this place. If one is present but not described here,
  read it by its names and units, and leave it out if its meaning is not clear.

## aquifer_vector (underlying rock/aquifer type)
- aquifer_class: dominant aquifer/rock type of the MWS (e.g. Alluvium = high-yield porous sediment).
- aquifer_classes: ordered list of all possible classes.
- aquifer_percentages: % of MWS area per class, same order as aquifer_classes.
- area: MWS area (ha). uid: MWS id.

## change_detection_degradation (farmland lost to worse land uses)
- farm_to_barren_area / farm_to_built_up_area / farm_to_scrub_land_area: farmland converted to that class (ha).
- farm_to_farm_area: farmland that stayed farmland (ha).
- total_degradation_area: total farmland degraded (ha) = sum of the three conversion keys.

## change_detection_tree_cover_decrease (deforestation)
- forest_to_barren_area / forest_to_built_up_area / forest_to_farm_area / forest_to_scrub_land_area:
  tree cover lost to that class (ha).
- forest_to_forest_area: tree cover that persisted (ha).
- total_tree_cover_decrease_area: total tree cover lost (ha).

## change_detection_tree_cover_increase (afforestation / regrowth)
- barren_to_forest_area / built_up_to_forest_area / farm_to_forest_area / scrub_land_to_forest_area:
  area that became tree cover from that class (ha).
- forest_to_forest_area: persisted tree cover (ha).
- total_tree_cover_increase_area: total tree cover gained (ha).

## change_detection_urbanization
- barren_shrub_to_built_up_area / tree_farm_to_built_up_area / water_to_built_up_area:
  area converted to built-up from that class (ha).
- built_up_to_built_up_area: built-up area that stayed built-up (ha).
- total_urbanization_area: total new built-up area (ha).

## croppingdrought_kharif (kharif season drought and crop-area stress)
Annual series (one value per year; units in annual_units):
- monsoon_onset: monsoon onset date (ISO date).
- dry_spell: number of dry spells in the kharif season (weeks-based count, "weeks" per units).
- no_drought / mild / moderate / severe: weeks of the kharif season in each drought class.
  These four sum to total_weeks.
- total_weeks: weeks assessed in the kharif season (23).
- kharif_cropped: kharif cropped area (sq km).
- kharif_cropped_area: kharif cropped area as % of the 2017-2024 normal kharif area. Can exceed 100%.
  Drought Manual thresholds: <=75% severe, <85% moderate, >=85% normal.
metadata.uid: MWS id.

## croppingintensity_annual (how intensively land is cropped)
- cropping_intensity: ratio = total cropped area / net sown area. 1.0 = single, 2.0 = double, 3.0 = triple cropping.
- single_cropped_area: cropped once a year (ha).
- single_kharif_cropped_area / single_non_kharif_cropped_area: the single-crop area split by season (ha).
- doubly_cropped_area / triply_cropped_area: cropped two or three seasons a year (ha).
metadata.area: MWS area (ha). metadata.sum_area: all land cropped in at least one of the years (ha).
The apps divide by sum_area for the share of land under single, double or triple cropping.

## forest_fire
- fire_count_per_year: detected fires per year. fire_frp_max_in_mw / fire_frp_mean_in_mw: max and mean
  fire radiative power (MW), a measure of fire intensity. 0 = no fires detected.

## forest_fringes (tree edges next to people and farms)
- area_under_tree_cover: tree cover in the MWS (ha).
- forest_fringe_area: area on the forest fringe (ha).
- mws_area: MWS area (ha).
- tree_degradation_fringe_area / tree_degradation_mws_area: tree degradation in the fringe / in the whole MWS (ha).
- tree_tree_cover_decrease_fringe_area / tree_tree_cover_decrease_mws_area: tree cover loss in the fringe / whole MWS (ha).

## hydrological_annual (water balance per agricultural year, depth in mm over the MWS)
- precipitation: rainfall. et: evapotranspiration (water lost to air via soil and plants).
- runoff: surface water leaving the MWS.
- delta_g: net change in groundwater storage that year. >0 = gain (recharge), <0 = depletion.
- g: cumulative groundwater change since the first year (running sum of delta_g).
- welldepth: estimated change in well water level (m). Negative = water table falling (deeper wells).
  [inferred from sign alignment with delta_g]

## hydrological_seasonal (same variables split by season; mm)
- precipitation_/et_/runoff_/delta_g_/g_ with suffix _kharif, _rabi, _zaid.
  Same meanings as hydrological_annual, for that season only.

## lulc_vector (land use / land cover, area per class per year, ha)
- built-up_area: settlements and infrastructure. barrenlands_area: bare land.
- tree_forest_area: trees/forest. shrub_scrub_area: shrubs and scrub.
- cropland_area: generic cropland. 0 here because cropland is split into the cropped classes below.
- single_kharif_cropped_area / single_non_kharif_cropped_area / doubly_cropped_area / triply_cropped_area:
  cropland by number of seasons cropped.
- k_water_area: water present in kharif only. kr_water_area: kharif and rabi. krz_water_area: all three
  seasons (perennial water).
metadata.area: MWS area (ha).

## mws_connectivity (drainage network)
- downstream_mws: uid of the MWS that this one drains into.
- upstream_mws: uid(s) of the MWS(s) draining into this one (stored as a string list).
- direction: flow direction code to the downstream MWS (D8-style 1-8). [inferred]

## mws_intersect_villages
- village_ids: villages overlapping this MWS.
- village_details.keys: village ids; village_details.values: matching entries with
  area_intersect (ha of village inside the MWS) and percentage_of_area (% of the MWS covered by it).

## ndvi (vegetation greenness, -1 to 1; higher = denser/healthier vegetation)
- crop_mean / tree_mean / shrub_mean: mean NDVI over cropland, trees, shrubs.
- crop_slope / tree_slope / shrub_slope: long-term trend slope of NDVI.
- crop_trend / tree_trend / shrub_trend: text label of the trend (Increasing, Decreasing, No trend).

## nrega_annual (MGNREGA works built, count of works per year)
- community_assets, irrigation_on_farms, land_restoration, off-farm_livelihood_assets,
  other_farm_works, plantations, soil_and_water_conservation: number of works in that category.
- time here is 2005-2024, which is longer than the other datasets.
metadata.mws_id: MWS id.

## restoration_vector (restoration opportunity, ha)
- excluded_areas: area excluded from restoration (already built-up, water, cropland, etc.).
- protection_area: area recommended for protection. mosaic_restoration_area: for mosaic restoration
  (mixed trees with farming). wide_scale_restoration_area: for large-scale restoration.

## river
- List of rivers/streams crossing the MWS. river_name may be null (unnamed stream).

## soge_vector (Stage of Groundwater Extraction, CGWB assessment; years in `time` are assessment years)
- class_name: category: Safe, Semi Critical, Critical, Over Exploited.
- soge_dev: stage of extraction %, = total extraction / annual extractable recharge x 100.
- groundwater_recharge_in_bcm: annual recharge. natural_discharge_in_bcm: natural outflow.
- groundwater_availability_in_bcm: extractable groundwater available.
- extraction_for_irrigation_in_bcm / extraction_for_domestic_and_industrial_in_bcm / total_extraction_in_bcm:
  extraction by use. Treat values as relative magnitudes. The "bcm" label looks too large for one MWS
  (possibly ham), so don't state it as a real volume. [inferred]
- -9999 = missing.

## soil_health
- area_under_cropping / area_under_tree_cover: ha of each in the MWS.
- n_/p_/k_mean_in_kg_per_ha: mean available nitrogen / phosphorus / potassium (kg/ha).
  Suffixes _p05 to _p95 are percentiles (5th to 95th) of the distribution within the MWS.
- oc_mean, oc_pXX: soil organic carbon (%) from the primary soil source.
- oc_olm_mean, oc_olm_pXX: soil organic carbon from the OpenLandMap source (cross-check).

## surfacewaterbodies_annual (water spread area, ha)
- kharif_area / rabi_area / zaid_area: surface water area in each season.
- total_area: water area counted for the year.
metadata.total_swb_area: total surface waterbody area in the MWS (ha).

## terrain
- terrain_cluster_id: terrain cluster class. terrain_description: text label (e.g. "Mostly Plains").
- plain_area / valley_area / ridge_area / slopy_area / hill_slope_area: area of each landform (ha).

## tree_in_grassland (trees within shrub/grass land; ha)
- shrubland_area / isolated_shrub_area / shrubs_trees_area / tree_in_shrubs_trees_area: area of each class.
- tree_in_tree_in_shrub_to_<class>_area: trees-in-shrubland area that changed to barren, built, crops,
  water (kharif / kharif+rabi / all-season), shrubs, or trees.
- tree_loss_in_tree_in_shrub_area: tree loss within that class.

## change_detection_cropintensity (land that moved between cropping levels, ha)
- `<from>_to_<to>_area`: e.g. double_to_triple_area went from two crops a year to three.
- total_change_crop_intensity_area: all land that changed level, up or down. It is not a loss.
- The years compared are not given; for a certain year use croppingintensity_annual.

## change_detection_shrubchange (shrub land converted, ha)
- shrub_to_<class>_area: shrub land that became that class. shrub_to_shrub_area: unchanged.
- total_change_area: all shrub land converted.

## drought_causality (why kharif weeks were classed as drought; ends earlier than the drought data)
- mild_ / severe_moderate_drought_causality: for each year, `keys` lists the combinations of reasons
  found. null or empty = none.
- SPI: rainfall below normal. Scanty rain: very little rain that week. VCI: how green the crops are.
  MAI: how much soil moisture crops had. "Area sown normal": sowing was not reduced.
- Use it only for the reasons. `values` do not match the drought weeks, so never quote them: the
  weeks come from croppingdrought_kharif.

## soil_type (dominant soil, from a coarse national map)
- topsoil_texture / subsoil_texture, soil_drainage_classes (how fast water drains), topsoil_ph /
  subsoil_ph, topsoil_organic_carbon / subsoil_organic_carbon (%).
- available_water_capacity_in_mm_per_m: water the soil can hold for crops, mm per metre of depth.
- bulk_density and exchange_capacity: how compact the soil is, and how well it holds nutrients.
- For nutrients and organic carbon prefer soil_health. A site still needs its own soil check.

## stream_order and drainage_density (stream network)
- stream_order.order / value: % share of each stream order; 1 = the smallest streams.
- drainage_density_std: km of stream per sq km. stream_order_length: total stream length (km).
  drainage_density_weighted: an internal score; do not quote it.
- These are for the whole micro-watershed, never for one site.

## dem
- min_elevation / mean_elevation / max_elevation: height above sea level (m).

## terrain_lulc_plain / terrain_lulc_slope (land use on plains / on slopes)
- cluster_name: the typical land use there. The `*_area` fields here are percentages, not hectares;
  they need not add up to 100.

## canal
- canal_name and project_name of each canal that crosses the micro-watershed. It does not say
  whether water reaches the fields.

## mws_intersect_swb
- One row per mapped waterbody in the micro-watershed; waterbodies_name is often missing. Use it for
  their number and names. Do not quote swb_uid or coordinates.

## canopy_cover_density / canopy_height (tree cover per year, ha)
- low_density_area / high_density_area: tree cover by how dense it is.
- short_trees_area / medium_trees_area / tall_trees_area: tree cover by height.
- missing_data_area: not measured.

## overall_tree_change (tree cover, start to end of the record)
- tree_cover_increase_area / tree_cover_decrease_area: tree cover gained / lost (ha).
- improvement_area / degradation_area / partially_degraded_area / no_change_area: condition of the
  tree cover that stayed (ha). improvement / degradation: the same as %.
- Its method differs from the change_detection_tree_cover datasets, so the figures differ. Quote one
  of them, not both.

## mining / factory_csr / lcw_conflict (mines, factories, land conflicts that touch the place)
- mining: 0 = none recorded; otherwise proposal and sector. "unknown" = no details. factory_csr:
  company_name and kind of site. lcw_conflict: title_of_conflict, from Land Conflict Watch.
- The lists are incomplete, so absent does not prove there is none. State only what the record says,
  never blame a company for a stress here, and never name a person or give an address or link.

## mws
- Codes of the river basin, sub-basin and watershed. Not useful to a reader.

## agroecological / green_credit / solar_power / wind_power (only in some places)
- Agroecological zone; green credit plantation sites; solar and wind power sites.
