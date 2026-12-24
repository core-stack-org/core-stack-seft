# CoRE Stack village data: field guide

## Global conventions
- A village row is keyed by `village_id` (census/LGD code, e.g. 159413) and `village_name`.
- Village rows are NOT micro-watershed rows: a village usually overlaps several micro-watersheds and a
  micro-watershed usually covers parts of several villages. Everything biophysical (hydrology, land
  cover, drought, groundwater, terrain, soil) lives on the micro-watershed and is described in the
  micro-watershed field guide; the datasets below are what exists for the village itself.
- These datasets make up a village's record, each a block under its own name:
  `social_economic_indicator` (census), `livestock` (livestock census), `facilities_proximity`
  (distance to services), `antyodaya` (Mission Antyodaya panchayat survey), `village_gp` (its gram
  panchayat) and `nrega_assets_village` (MGNREGA works).
- Where a village had no match in a source table, that dataset's block is absent or its counts are 0.
  A block of zeros across a whole dataset means the village was not matched, not that the village has
  nothing; do not report it as a real zero.
- `*_in_hac` means hectares (ha). `*_distance` means kilometres (km). `*_cat_value` is a 0-1
  normalised score and the paired `*_cat_cluster` is its LOW / MEDIUM / HIGH band.
- Yes/no fields come as 0/1 (`is_*`, most `availability_of_*`); a few `availability_of_*` are text
  categories instead (e.g. "Open kuccha", "<50%", "8-12 hrs"). Null means not reported.

## social_economic_indicator (Census socio-economics)
- total_population: village population (count).
- literacy_rate: % literate.
- total_sc_population / total_st_population: Scheduled Caste / Scheduled Tribe population (count).
- sc / st: those populations as % of total_population.
- Population size sets the scale for everything else: the same count of works or facilities means
  very different things in a village of 300 and one of 3,000.

## livestock (livestock census per village)
- cattle_total, buffalo_total, goat_total, sheep_total, pig_total: head count by species.
- large_animals_total: cattle + buffalo. small_animals_total: goat + sheep (+ pig where reported).
- all_livestock_total: all species.
- Large animals need fodder and daily water; small ruminants point to grazing on commons and to
  poorer households. Read against the micro-watershed's grazing land and water availability.

## facilities_proximity (road distance to the nearest facility, km)
- Health: health_sub_cen_distance (sub-centre), health_phc_distance (PHC), health_chc_distance (CHC),
  health_dis_h_distance (district hospital), health_s_t_h_distance (state/teaching hospital).
- Education: school_primary_distance, school_upper_primary_distance, school_secondary_distance,
  school_higher_secondary_distance, college_distance, universities_distance.
- Finance and services: bank_branch_distance, bank_atm_distance, bank_mitra_distance (banking
  correspondent), csc_distance (Common Service Centre), pds_distance (ration shop).
- Agri economy: apmc_markets_distance, agri_industry_markets_trading_distance,
  agri_industry_agri_processing_distance, agri_industry_storage_warehousing_distance,
  agri_industry_agri_support_infrastructure_distance, agri_industry_dairy_animal_husbandry_distance,
  agri_industry_co_operatives_societies_distance, agri_industry_industrial_manufacturing_distance,
  agri_industry_distribution_utilities_distance.
- Rollups: each `*_cat_distance` is the distance to the nearest facility in that category and the
  paired `*_facility_label` names which facility that was, e.g. essential_health_cat_distance 6.02
  with essential_health_facility_label "Primary Health Centre". Categories: essential_health,
  advanced_health, essential_education, higher_education, essential_services, financial_inclusion,
  livestock, post_harvest, apmc_markets, agri_support_infra, cooperative.
- These are distances, computed from facility locations; they do not say the facility works or is
  staffed. A long distance to markets and storage matters most where cropping is already intensive.

## antyodaya (Mission Antyodaya panchayat survey, ~200 fields)
Thematic scores, each a 0-1 `*_cat_value` with a LOW/MEDIUM/HIGH `*_cat_cluster`:
- Agriculture: agriculture_land_cultivation, agriculture_irrigation_watershed,
  agriculture_organic_farming, agriculture_support_services, agricultural_markets.
- Livelihoods: livelihoods_employment, livelihoods_common_resources, livelihoods_forest_resources,
  livelihoods_fisheries, livelihoods_alternative_farming, livelihoods_cottage_traditional_industry.
- Services and infrastructure: civic_infrastructure, road_connectivity, energy_access,
  water_sanitation, housing_quality, financial_inclusion, social_protection, maternal_child_health,
  livestock_veterinary, institutionalization.
Land and irrigation (ha):
- total_cultivable_area_in_hac, net_sown_area_in_hac, net_sown_area_kharif_in_hac,
  net_sown_area_rabi_in_hac, net_sown_area_other_in_hac, area_irrigated_in_hac.
- availability_of_major_source_of_irrigation (text), no_of_farmers_using_drip_sprinkler,
  total_no_of_farmers, total_no_farmers_adopted_organic_farming,
  total_no_of_farmers_registered_under_pmkpy (PM-Kisan),
  total_no_of_farmers_received_benefit_under_pmfby (crop insurance),
  total_no_of_farmers_add_fert_in_soil_as_per_report (soil-health-card follow-through).
Households (counts; the denominator is total_hhd):
- total_hhd, total_hhd_engaged_in_farm_activities, total_hhd_having_bpl_cards,
  total_hhd_with_kuccha_wall_kuccha_roof, total_hhd_have_got_pmay_house,
  total_hhd_in_pmay_permanent_wait_list, total_hhd_got_benefit_under_state_housing_scheme,
  total_hhd_having_piped_water_connection, total_hhd_not_having_sanitary_latrines,
  total_hhd_with_clean_energy, total_hhd_availing_pmuy_benefits (LPG),
  total_hhd_availing_pmjdy_bank_ac, total_hhd_availing_pension_under_nsap,
  total_hhd_registered_under_pmjay, total_hhd_mobilized_into_shg / _into_pg,
  total_hhd_engaged_cottage_small_scale_units, total_hhd_source_of_minor_forest_production.
- Fields starting gp_ cover the whole Gram Panchayat, not this village alone:
  gp_total_hhd_eligible_under_nfsa, gp_total_hhd_receiving_food_grains_from_fps,
  gp_total_no_of_eligible_beneficiaries_under_pmjay,
  gp_total_no_of_beneficiaries_receiving_benefits_under_pmjay. Never mix them with the village counts
  in a ratio.
Health, nutrition, children:
- total_no_of_pregnant_women (+ _receiving_services_under_icds), total_anemic_pregnant_women,
  total_no_of_lactating_mothers (+ _receiving_services_under_icds),
  total_no_of_women_delivered_babies_at_hospitals_registered_asha,
  total_no_of_newly_born_children, total_no_of_newly_born_underweight_children,
  total_childs_aged_0_to_3_years (+ _immunized, + _reg_under_aanganwadi),
  total_childs_aged_3_to_6_years_reg_under_aanganwadi, total_no_of_registered_children_in_anganwadi,
  total_childs_categorized_non_stunted_as_per_icds, total_underweight_child_age_under_6_years,
  total_no_of_young_anemic_children_6_59_months_in_icds_cas, total_no_of_children_in_icds_cas,
  total_male_child_age_bw_0_6 / total_female_child_age_bw_0_6,
  total_no_of_eligible_beneficiaries_under_pmmvy (+ _receiving_benefits_under_pmmvy).
Facilities in the village (0/1 unless noted):
- is_aanganwadi_centre_available, is_early_childhood_edu_provided_in_anganwadi,
  is_veterinary_hospital_available, is_bank_available, is_atm_available, is_post_office_available,
  is_bank_buss_correspondent_with_internet, is_fertilizer_shop_available,
  is_govt_seed_centre_available, is_soil_testing_centre_available, is_common_pastures_available,
  is_community_waste_disposal_system, is_community_biogas_waste_recycle_for_production,
  is_village_connected_to_all_weather_road, is_handloom, is_handicrafts, is_sericulture,
  is_bee_farming.
- availability_of_panchayat_bhawan, _public_library, _public_information_board (text),
  _food_storage_warehouse, _railway_station, _milk_routes, _rain_harvest_system,
  _watershed_dev_project, _community_forest, _minor_forest_production, _fish_farming,
  _fish_community_ponds, _aquaculture_ext_facility, _poultry_dev_project, _goatary_dev_project,
  _pigery_development, _cottage_small_scale_units, _elect_supply_to_msme,
  _mother_child_health_facilities, _livestock_extension_services (text), _market, _public_transport,
  _fpos_pacs.
- Text-valued ones: availability_of_drainage_system ("Open kuccha", "Open pucca uncovered", ...),
  availability_of_internal_pucca_road ("Not covered", "Partially covered", ...),
  availability_of_piped_tap_water ("<50%", "50-100%"),
  availablility_hours_of_domestic_electricity ("8-12 hrs", ">12 hrs") - note the misspelled key.
Panchayat institutions and MGNREGA budget:
- total_no_of_elected_representatives, total_no_of_elect_rep_oriented_under_rgsa,
  total_no_of_elect_rep_undergone_training_under_rgsa, total_shg, total_no_of_shg_promoted,
  total_shg_accessed_bank_loans, shg_pen_feat_value (SHG penetration).
- total_approved_labour_budget_for_year and
  total_expenditure_approved_under_nrm_labour_budget_during_yr (rupees): the second is the
  natural-resource-management share of the MGNREGA labour budget, i.e. how much of the village's
  guaranteed-work money is already pointed at land and water work.
- Caveat: Mission Antyodaya is self-reported by the panchayat and its units are inconsistent between
  panchayats: some report areas in hectares and some in acres, and small counts are often rounded to
  multiples of 5 or 10. Figures in the hundreds of thousands for the labour budget are rupees. Treat
  the whole dataset as directional, not measured, and prefer the census and the sensed
  micro-watershed data wherever they overlap.

## village_gp
- gp_name: the gram panchayat the village belongs to. "Unknown" = not matched; do not guess it. Use
  the name in proposals and letters. gp_id is internal.

## nrega_assets_village (MGNREGA works in this village)
- Number of works per year in each category, for the years in `time`: community_assets,
  irrigation_on_farms, land_restoration, off-farm_livelihood_assets, other_farm_works, plantations,
  soil_and_water_conservation.
- These are the village's own works; use them for a village, not the micro-watershed's count. Only
  works that could be matched to the village are counted, so the real number can be higher.

## Reading a village against its micro-watersheds
- A village's land and water condition comes from the micro-watersheds it overlaps, each with its own
  area of overlap. A village can sit across a wet micro-watershed and a stressed one at once, so an
  average across them can hide the stress; look at the larger overlaps first and say which part of
  the village a finding applies to.
- Where the two disagree - the survey says irrigation is available but the micro-watershed shows
  falling rabi water and groundwater depletion - the sensed data is the better evidence of what is
  happening on the ground, and the survey tells you what the panchayat has on record.
