pub struct DungeonCommandMapping {
    pub content_id: &'static str,
    pub shard_name: &'static str,
    pub instance_name: &'static str,
    pub loot_room_name: Option<&'static str>,
    pub start_date_name: Option<&'static str>,
    pub duration_days: Option<i32>,
    pub last_visit_name: Option<&'static str>,
    pub fallback_content: &'static str,
    pub return_shard_name: &'static str,
}

// TODO: Strikes and other overworld content should not share scores, but have unique scores instead
pub const INSTANCES: [DungeonCommandMapping; 55] = [
    // Misc - might not stick here, but something needs to set players' content when on non-expiring instances (yes I'm counting overworld instances re-shuffling you). Instance name is empty to prevent the value from resetting.
    DungeonCommandMapping {content_id: "build", shard_name: "build", instance_name: "", loot_room_name: None, start_date_name: None, duration_days: None, last_visit_name: None, fallback_content: "build", return_shard_name: "build"},
    DungeonCommandMapping {content_id: "plots", shard_name: "plots", instance_name: "", loot_room_name: None, start_date_name: None, duration_days: None, last_visit_name: None, fallback_content: "plots", return_shard_name: "plots"},
    DungeonCommandMapping {content_id: "playerplots", shard_name: "playerplots", instance_name: "", loot_room_name: None, start_date_name: None, duration_days: None, last_visit_name: None, fallback_content: "playerplots", return_shard_name: "playerplots"},
    DungeonCommandMapping {content_id: "guildplots", shard_name: "guildplots", instance_name: "", loot_room_name: None, start_date_name: None, duration_days: None, last_visit_name: None, fallback_content: "guildplots", return_shard_name: "guildplots"},


    // Tutorial (special case)
    DungeonCommandMapping {content_id: "tutorial", shard_name: "tutorial", instance_name: "InstanceTutorial", loot_room_name: None, start_date_name: Some("StartDateTutorial"), duration_days: Some(7), last_visit_name: None, fallback_content: "tutorial", return_shard_name: "tutorial"},


    // Valley overworld/quest instances - resets your instance number, leaves quest worlds, but keeps you on the same overworld. Duration is None to force your instance to reset each week.
    DungeonCommandMapping {content_id: "valley", shard_name: "valley", instance_name: "InstanceValley", loot_room_name: None, start_date_name: None, duration_days: None, last_visit_name: Some("LastVisitValley"), fallback_content: "valley", return_shard_name: "valley"},
    DungeonCommandMapping {content_id: "valleyquests", shard_name: "valley", instance_name: "InstanceValley", loot_room_name: None, start_date_name: None, duration_days: None, last_visit_name: Some("LastVisitValley"), fallback_content: "valley", return_shard_name: "valley"},

    // Valley persistent content
    DungeonCommandMapping {content_id: "labs", shard_name: "labs", instance_name: "InstanceLabs", loot_room_name: Some("LootRoomLabs"), start_date_name: Some("StartDateLabs"), duration_days: Some(21), last_visit_name: Some("LastVisitLabs"), fallback_content: "valley", return_shard_name: "valley"},
    DungeonCommandMapping {content_id: "white", shard_name: "white", instance_name: "InstanceWhite", loot_room_name: Some("LootRoomWhite"), start_date_name: Some("StartDateWhite"), duration_days: Some(21), last_visit_name: Some("LastVisitWhite"), fallback_content: "valley", return_shard_name: "valley"},
    DungeonCommandMapping {content_id: "orange", shard_name: "orange", instance_name: "InstanceOrange", loot_room_name: Some("LootRoomOrange"), start_date_name: Some("StartDateOrange"), duration_days: Some(21), last_visit_name: Some("LastVisitOrange"), fallback_content: "valley", return_shard_name: "valley"},
    DungeonCommandMapping {content_id: "magenta", shard_name: "magenta", instance_name: "InstanceMagenta", loot_room_name: Some("LootRoomMagenta"), start_date_name: Some("StartDateMagenta"), duration_days: Some(21), last_visit_name: Some("LastVisitMagenta"), fallback_content: "valley", return_shard_name: "valley"},
    DungeonCommandMapping {content_id: "lightblue", shard_name: "lightblue", instance_name: "InstanceLightBlue", loot_room_name: Some("LootRoomLightBlue"), start_date_name: Some("StartDateLightBlue"), duration_days: Some(21), last_visit_name: Some("LastVisitLightBlue"), fallback_content: "valley", return_shard_name: "valley"},
    DungeonCommandMapping {content_id: "yellow", shard_name: "yellow", instance_name: "InstanceYellow", loot_room_name: Some("LootRoomYellow"), start_date_name: Some("StartDateYellow"), duration_days: Some(21), last_visit_name: Some("LastVisitYellow"), fallback_content: "valley", return_shard_name: "valley"},
    DungeonCommandMapping {content_id: "willows", shard_name: "willows", instance_name: "InstanceWillows", loot_room_name: Some("LootRoomWillows"), start_date_name: Some("StartDateWillows"), duration_days: Some(21), last_visit_name: Some("LastVisitWillows"), fallback_content: "valley", return_shard_name: "valley"},
    DungeonCommandMapping {content_id: "reverie", shard_name: "reverie", instance_name: "InstanceReverie", loot_room_name: Some("LootRoomReverie"), start_date_name: Some("StartDateReverie"), duration_days: Some(21), last_visit_name: Some("LastVisitReverie"), fallback_content: "valley", return_shard_name: "valley"},

    // Valley ephemeral content
    DungeonCommandMapping {content_id: "corridors", shard_name: "corridors", instance_name: "InstanceCorridors", loot_room_name: None, start_date_name: None, duration_days: None, last_visit_name: None, fallback_content: "valley", return_shard_name: "valley"},
    DungeonCommandMapping {content_id: "azacor", shard_name: "valley", instance_name: "R1Access" /*InstanceAzacor*/, loot_room_name: None, start_date_name: None, duration_days: None, last_visit_name: None, fallback_content: "valley", return_shard_name: "valley"},
    DungeonCommandMapping {content_id: "verdant", shard_name: "valley", instance_name: "R1Access" /*InstanceVerdant*/, loot_room_name: None, start_date_name: None, duration_days: None, last_visit_name: None, fallback_content: "valley", return_shard_name: "valley"},
    DungeonCommandMapping {content_id: "sanctum", shard_name: "valley", instance_name: "R1Access" /*InstanceSanctum*/, loot_room_name: None, start_date_name: None, duration_days: None, last_visit_name: None, fallback_content: "valley", return_shard_name: "valley"},
    DungeonCommandMapping {content_id: "koal", shard_name: "valley", instance_name: "R1Access" /*InstanceKoal*/, loot_room_name: None, start_date_name: None, duration_days: None, last_visit_name: None, fallback_content: "valley", return_shard_name: "valley"},
    DungeonCommandMapping {content_id: "snowspirit", shard_name: "valley", instance_name: "R1Access" /*InstanceSnowSpirit*/, loot_room_name: None, start_date_name: None, duration_days: None, last_visit_name: None, fallback_content: "valley", return_shard_name: "valley"},


    // Isles overworld/quest instances
    DungeonCommandMapping {content_id: "isles", shard_name: "isles", instance_name: "InstanceIsles", loot_room_name: None, start_date_name: None, duration_days: None, last_visit_name: Some("LastVisitIsles"), fallback_content: "isles", return_shard_name: "isles"},
    DungeonCommandMapping {content_id: "islesquests", shard_name: "isles", instance_name: "InstanceIsles", loot_room_name: None, start_date_name: None, duration_days: None, last_visit_name: Some("LastVisitIsles"), fallback_content: "isles", return_shard_name: "isles"},

    // Isles persistent content
    DungeonCommandMapping {content_id: "lime", shard_name: "lime", instance_name: "InstanceLime", loot_room_name: Some("LootRoomLime"), start_date_name: Some("StartDateLime"), duration_days: Some(21), last_visit_name: Some("LastVisitLime"), fallback_content: "isles", return_shard_name: "isles"},
    DungeonCommandMapping {content_id: "pink", shard_name: "pink", instance_name: "InstancePink", loot_room_name: Some("LootRoomPink"), start_date_name: Some("StartDatePink"), duration_days: Some(21), last_visit_name: Some("LastVisitPink"), fallback_content: "isles", return_shard_name: "isles"},
    DungeonCommandMapping {content_id: "gray", shard_name: "gray", instance_name: "InstanceGray", loot_room_name: Some("LootRoomGray"), start_date_name: Some("StartDateGray"), duration_days: Some(21), last_visit_name: Some("LastVisitGray"), fallback_content: "isles", return_shard_name: "isles"},
    DungeonCommandMapping {content_id: "lightgray", shard_name: "lightgray", instance_name: "InstanceLightGray", loot_room_name: Some("LootRoomLightGray"), start_date_name: Some("StartDateLightGray"), duration_days: Some(21), last_visit_name: Some("LastVisitLightGray"), fallback_content: "isles", return_shard_name: "isles"},
    DungeonCommandMapping {content_id: "cyan", shard_name: "cyan", instance_name: "InstanceCyan", loot_room_name: Some("LootRoomCyan"), start_date_name: Some("StartDateCyan"), duration_days: Some(21), last_visit_name: Some("LastVisitCyan"), fallback_content: "isles", return_shard_name: "isles"},
    DungeonCommandMapping {content_id: "purple", shard_name: "purple", instance_name: "InstancePurple", loot_room_name: Some("LootRoomPurple"), start_date_name: Some("StartDatePurple"), duration_days: Some(21), last_visit_name: Some("LastVisitPurple"), fallback_content: "isles", return_shard_name: "isles"},
    DungeonCommandMapping {content_id: "teal", shard_name: "teal", instance_name: "InstanceTeal", loot_room_name: Some("LootRoomTeal"), start_date_name: Some("StartDateTeal"), duration_days: Some(21), last_visit_name: Some("LastVisitTeal"), fallback_content: "isles", return_shard_name: "isles"},
    DungeonCommandMapping {content_id: "shiftingcity", shard_name: "shiftingcity", instance_name: "InstanceShifting", loot_room_name: Some("LootRoomShifting"), start_date_name: Some("StartDateShifting"), duration_days: Some(21), last_visit_name: Some("LastVisitShifting"), fallback_content: "isles", return_shard_name: "isles"},
    DungeonCommandMapping {content_id: "forum", shard_name: "forum", instance_name: "InstanceForum", loot_room_name: Some("LootRoomForum"), start_date_name: Some("StartDateForum"), duration_days: Some(21), last_visit_name: Some("LastVisitForum"), fallback_content: "isles", return_shard_name: "isles"},

    // Isles ephemeral content
    DungeonCommandMapping {content_id: "mist", shard_name: "isles", instance_name: "R2Access" /*InstanceMist*/, loot_room_name: None, start_date_name: None, duration_days: None, last_visit_name: None, fallback_content: "isles", return_shard_name: "isles"},
    DungeonCommandMapping {content_id: "remorse", shard_name: "isles", instance_name: "R2Access" /*InstanceRemorse*/, loot_room_name: None, start_date_name: None, duration_days: None, last_visit_name: None, fallback_content: "isles", return_shard_name: "isles"},
    DungeonCommandMapping {content_id: "rush", shard_name: "rush", instance_name: "InstanceRush", loot_room_name: Some("LootroomRush"), start_date_name: None, duration_days: None, last_visit_name: None, fallback_content: "isles", return_shard_name: "isles"},
    DungeonCommandMapping {content_id: "depths", shard_name: "depths", instance_name: "InstanceDepths", loot_room_name: Some("LootroomDepths"), start_date_name: None, duration_days: None, last_visit_name: None, fallback_content: "isles", return_shard_name: "isles"},


    // SKT - special case, should probably be split into story and normal versions; otherwise, there's no good way to send players to ring outside the story version
    DungeonCommandMapping {content_id: "skt", shard_name: "skt", instance_name: "InstanceSKT", loot_room_name: Some("DSKTChests"), start_date_name: Some("StartDateSKT"), duration_days: Some(7), last_visit_name: Some("LastVisitSKT"), fallback_content: "isles", return_shard_name: "isles"},


    // Ring overworld/quest instances
    DungeonCommandMapping {content_id: "ring", shard_name: "ring", instance_name: "InstanceRing", loot_room_name: None, start_date_name: None, duration_days: None, last_visit_name: Some("LastVisitRing"), fallback_content: "ring", return_shard_name: "ring"},
    DungeonCommandMapping {content_id: "ringquests", shard_name: "ring", instance_name: "InstanceRing", loot_room_name: None, start_date_name: None, duration_days: None, last_visit_name: Some("LastVisitRing"), fallback_content: "ring", return_shard_name: "ring"},
    DungeonCommandMapping {content_id: "land_of_storms", shard_name: "ring", instance_name: "InstanceRing", loot_room_name: None, start_date_name: None, duration_days: None, last_visit_name: Some("LastVisitRing"), fallback_content: "ring", return_shard_name: "ring"},

    // Ring persistent content
    DungeonCommandMapping {content_id: "blue", shard_name: "blue", instance_name: "InstanceBlue", loot_room_name: Some("LootRoomBlue"), start_date_name: Some("StartDateBlue"), duration_days: Some(21), last_visit_name: Some("LastVisitBlue"), fallback_content: "ring", return_shard_name: "ring"},
    DungeonCommandMapping {content_id: "brown", shard_name: "brown", instance_name: "InstanceBrown", loot_room_name: Some("LootRoomBrown"), start_date_name: Some("StartDateBrown"), duration_days: Some(21), last_visit_name: Some("LastVisitBrown"), fallback_content: "ring", return_shard_name: "ring"},
    DungeonCommandMapping {content_id: "indigo", shard_name: "indigo", instance_name: "InstanceIndigo", loot_room_name: Some("LootRoomIndigo"), start_date_name: Some("StartDateIndigo"), duration_days: Some(21), last_visit_name: Some("LastVisitIndigo"), fallback_content: "ring", return_shard_name: "ring"},
    DungeonCommandMapping {content_id: "fortune", shard_name: "fortune", instance_name: "InstanceFortune", loot_room_name: Some("LootRoomFortune"), start_date_name: Some("StartDateFortune"), duration_days: Some(21), last_visit_name: Some("LastVisitFortune"), fallback_content: "ring", return_shard_name: "ring"},
    DungeonCommandMapping {content_id: "hexfall", shard_name: "hexfall", instance_name: "InstanceHexfall", loot_room_name: Some("LootRoomHexfall"), start_date_name: Some("StartDateHexfall"), duration_days: Some(21), last_visit_name: Some("LastVisitHexfall"), fallback_content: "ring", return_shard_name: "ring"},

    // Ring ephemeral content
    DungeonCommandMapping {content_id: "ruin", shard_name: "ruin", instance_name: "InstanceRuin", loot_room_name: Some("LootRoomRuin"), start_date_name: None, duration_days: None, last_visit_name: None, fallback_content: "ring", return_shard_name: "ring"},
    DungeonCommandMapping {content_id: "portal", shard_name: "portal", instance_name: "InstancePortal", loot_room_name: Some("LootRoomPortal"), start_date_name: None, duration_days: None, last_visit_name: None, fallback_content: "ring", return_shard_name: "ring"},
    DungeonCommandMapping {content_id: "gallery", shard_name: "gallery", instance_name: "InstanceGallery", loot_room_name: Some("LootRoomGallery"), start_date_name: None, duration_days: None, last_visit_name: None, fallback_content: "ring", return_shard_name: "ring"},
    DungeonCommandMapping {content_id: "godspore", shard_name: "ring", instance_name: "InstanceGodspore", loot_room_name: Some("LootRoomGodspore"), start_date_name: None, duration_days: None, last_visit_name: None, fallback_content: "ring", return_shard_name: "ring"},
    DungeonCommandMapping {content_id: "zenith", shard_name: "zenith", instance_name: "InstanceZenith", loot_room_name: Some("LootRoomZenith"), start_date_name: None, duration_days: None, last_visit_name: None, fallback_content: "ring", return_shard_name: "ring"},
    DungeonCommandMapping {content_id: "skr", shard_name: "ring", instance_name: "DR3Access", loot_room_name: None, start_date_name: None, duration_days: None, last_visit_name: None, fallback_content: "ring", return_shard_name: "ring"},
    DungeonCommandMapping {content_id: "ampedcoven", shard_name: "ring", instance_name: "DR3Access", loot_room_name: None, start_date_name: None, duration_days: None, last_visit_name: None, fallback_content: "ring", return_shard_name: "ring"},
    DungeonCommandMapping {content_id: "intruder", shard_name: "ring", instance_name: "DR3Access", loot_room_name: None, start_date_name: None, duration_days: None, last_visit_name: None, fallback_content: "ring", return_shard_name: "ring"},
    DungeonCommandMapping {content_id: "aurora", shard_name: "ring", instance_name: "DR3Access", loot_room_name: None, start_date_name: None, duration_days: None, last_visit_name: None, fallback_content: "ring", return_shard_name: "ring"},
    DungeonCommandMapping {content_id: "rekkengulch", shard_name: "ring", instance_name: "DR3Access", loot_room_name: None, start_date_name: None, duration_days: None, last_visit_name: None, fallback_content: "ring", return_shard_name: "ring"},
];
