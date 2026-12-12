struct DungeonCommandMapping {
    content_name: &'static str,
    shard_name: Option<&'static str>,
    instance_name: &'static str,
    loot_room_name: Option<&'static str>,
    start_date_name: Option<&'static str>,
    duration_days: Option<i32>,
    last_visit_name: Option<&'static str>,
    fallback_content: &'static str,
    return_shard_name: &'static str,
}

const DUNGEONS: [DungeonCommandMapping; 51] = [
    // Note: Does not contain plots or build shard at this time, since they do not expire.

    // Tutorial (special case)
    DungeonCommandMapping {content_name: "tutorial", shard_name: Some("tutorial"), instance_name: "InstanceTutorial", loot_room_name: None, start_date_name: Some("StartDateTutorial"), duration_days: Some(7), last_visit_name: None, fallback_content: "tutorial", return_shard_name: "tutorial"},


    // Valley overworld/quest instances - resets your instance number, leaves quest worlds, but keeps you on the same overworld
    DungeonCommandMapping {content_name: "valley", shard_name: Some("valley"), instance_name: "InstanceValley", loot_room_name: None, start_date_name: None, duration_days: Some(-14), last_visit_name: Some("LastVisitValley"), fallback_content: "valley", return_shard_name: "valley"},
    DungeonCommandMapping {content_name: "valleyquests", shard_name: Some("valley"), instance_name: "InstanceValley", loot_room_name: None, start_date_name: None, duration_days: Some(-14), last_visit_name: Some("LastVisitValley"), fallback_content: "valley", return_shard_name: "valley"},

    // Valley persistent content
    DungeonCommandMapping {content_name: "labs", shard_name: Some("labs"), instance_name: "InstanceLabs", loot_room_name: Some("LootRoomLabs"), start_date_name: Some("StartDateLabs"), duration_days: Some(21), last_visit_name: Some("LastVisitLabs"), fallback_content: "valley", return_shard_name: "valley"},
    DungeonCommandMapping {content_name: "white", shard_name: Some("white"), instance_name: "InstanceWhite", loot_room_name: Some("LootRoomWhite"), start_date_name: Some("StartDateWhite"), duration_days: Some(21), last_visit_name: Some("LastVisitWhite"), fallback_content: "valley", return_shard_name: "valley"},
    DungeonCommandMapping {content_name: "orange", shard_name: Some("orange"), instance_name: "InstanceOrange", loot_room_name: Some("LootRoomOrange"), start_date_name: Some("StartDateOrange"), duration_days: Some(21), last_visit_name: Some("LastVisitOrange"), fallback_content: "valley", return_shard_name: "valley"},
    DungeonCommandMapping {content_name: "magenta", shard_name: Some("magenta"), instance_name: "InstanceMagenta", loot_room_name: Some("LootRoomMagenta"), start_date_name: Some("StartDateMagenta"), duration_days: Some(21), last_visit_name: Some("LastVisitMagenta"), fallback_content: "valley", return_shard_name: "valley"},
    DungeonCommandMapping {content_name: "lightblue", shard_name: Some("lightblue"), instance_name: "InstanceLightBlue", loot_room_name: Some("LootRoomLightBlue"), start_date_name: Some("StartDateLightBlue"), duration_days: Some(21), last_visit_name: Some("LastVisitLightBlue"), fallback_content: "valley", return_shard_name: "valley"},
    DungeonCommandMapping {content_name: "yellow", shard_name: Some("yellow"), instance_name: "InstanceYellow", loot_room_name: Some("LootRoomYellow"), start_date_name: Some("StartDateYellow"), duration_days: Some(21), last_visit_name: Some("LastVisitYellow"), fallback_content: "valley", return_shard_name: "valley"},
    DungeonCommandMapping {content_name: "willows", shard_name: Some("willows"), instance_name: "InstanceWillows", loot_room_name: Some("LootRoomWillows"), start_date_name: Some("StartDateWillows"), duration_days: Some(21), last_visit_name: Some("LastVisitWillows"), fallback_content: "valley", return_shard_name: "valley"},
    DungeonCommandMapping {content_name: "reverie", shard_name: Some("reverie"), instance_name: "InstanceReverie", loot_room_name: Some("LootRoomReverie"), start_date_name: Some("StartDateReverie"), duration_days: Some(21), last_visit_name: Some("LastVisitReverie"), fallback_content: "valley", return_shard_name: "valley"},

    // Valley ephemeral content
    DungeonCommandMapping {content_name: "corridors", shard_name: Some("corridors"), instance_name: "InstanceCorridors", loot_room_name: None, start_date_name: None, duration_days: None, last_visit_name: None, fallback_content: "valley", return_shard_name: "valley"},
    DungeonCommandMapping {content_name: "azacor", shard_name: Some("valley"), instance_name: "R1Access", loot_room_name: None, start_date_name: None, duration_days: None, last_visit_name: None, fallback_content: "valley", return_shard_name: "valley"},
    DungeonCommandMapping {content_name: "verdant", shard_name: Some("valley"), instance_name: "R1Access", loot_room_name: None, start_date_name: None, duration_days: None, last_visit_name: None, fallback_content: "valley", return_shard_name: "valley"},
    DungeonCommandMapping {content_name: "sanctum", shard_name: Some("valley"), instance_name: "R1Access", loot_room_name: None, start_date_name: None, duration_days: None, last_visit_name: None, fallback_content: "valley", return_shard_name: "valley"},
    DungeonCommandMapping {content_name: "koal", shard_name: Some("valley"), instance_name: "R1Access", loot_room_name: None, start_date_name: None, duration_days: None, last_visit_name: None, fallback_content: "valley", return_shard_name: "valley"},
    DungeonCommandMapping {content_name: "snowspirit", shard_name: Some("valley"), instance_name: "R1Access", loot_room_name: None, start_date_name: None, duration_days: None, last_visit_name: None, fallback_content: "valley", return_shard_name: "valley"},


    // Isles overworld/quest instances
    DungeonCommandMapping {content_name: "isles", shard_name: Some("isles"), instance_name: "InstanceIsles", loot_room_name: None, start_date_name: None, duration_days: Some(-14), last_visit_name: Some("LastVisitIsles"), fallback_content: "isles", return_shard_name: "isles"},
    DungeonCommandMapping {content_name: "islesquests", shard_name: Some("isles"), instance_name: "InstanceIsles", loot_room_name: None, start_date_name: None, duration_days: Some(-14), last_visit_name: Some("LastVisitIsles"), fallback_content: "isles", return_shard_name: "isles"},

    // Isles persistent content
    DungeonCommandMapping {content_name: "lime", shard_name: Some("lime"), instance_name: "InstanceLime", loot_room_name: Some("LootRoomLime"), start_date_name: Some("StartDateLime"), duration_days: Some(21), last_visit_name: Some("LastVisitLime"), fallback_content: "isles", return_shard_name: "isles"},
    DungeonCommandMapping {content_name: "pink", shard_name: Some("pink"), instance_name: "InstancePink", loot_room_name: Some("LootRoomPink"), start_date_name: Some("StartDatePink"), duration_days: Some(21), last_visit_name: Some("LastVisitPink"), fallback_content: "isles", return_shard_name: "isles"},
    DungeonCommandMapping {content_name: "gray", shard_name: Some("gray"), instance_name: "InstanceGray", loot_room_name: Some("LootRoomGray"), start_date_name: Some("StartDateGray"), duration_days: Some(21), last_visit_name: Some("LastVisitGray"), fallback_content: "isles", return_shard_name: "isles"},
    DungeonCommandMapping {content_name: "lightgray", shard_name: Some("lightgray"), instance_name: "InstanceLightGray", loot_room_name: Some("LootRoomLightGray"), start_date_name: Some("StartDateLightGray"), duration_days: Some(21), last_visit_name: Some("LastVisitLightGray"), fallback_content: "isles", return_shard_name: "isles"},
    DungeonCommandMapping {content_name: "cyan", shard_name: Some("cyan"), instance_name: "InstanceCyan", loot_room_name: Some("LootRoomCyan"), start_date_name: Some("StartDateCyan"), duration_days: Some(21), last_visit_name: Some("LastVisitCyan"), fallback_content: "isles", return_shard_name: "isles"},
    DungeonCommandMapping {content_name: "purple", shard_name: Some("purple"), instance_name: "InstancePurple", loot_room_name: Some("LootRoomPurple"), start_date_name: Some("StartDatePurple"), duration_days: Some(21), last_visit_name: Some("LastVisitPurple"), fallback_content: "isles", return_shard_name: "isles"},
    DungeonCommandMapping {content_name: "teal", shard_name: Some("teal"), instance_name: "InstanceTeal", loot_room_name: Some("LootRoomTeal"), start_date_name: Some("StartDateTeal"), duration_days: Some(21), last_visit_name: Some("LastVisitTeal"), fallback_content: "isles", return_shard_name: "isles"},
    DungeonCommandMapping {content_name: "shiftingcity", shard_name: Some("shiftingcity"), instance_name: "InstanceShifting", loot_room_name: Some("LootRoomShifting"), start_date_name: Some("StartDateShifting"), duration_days: Some(21), last_visit_name: Some("LastVisitShifting"), fallback_content: "isles", return_shard_name: "isles"},
    DungeonCommandMapping {content_name: "forum", shard_name: Some("forum"), instance_name: "InstanceForum", loot_room_name: Some("LootRoomForum"), start_date_name: Some("StartDateForum"), duration_days: Some(21), last_visit_name: Some("LastVisitForum"), fallback_content: "isles", return_shard_name: "isles"},

    // Isles ephemeral content
    DungeonCommandMapping {content_name: "mist", shard_name: Some("isles"), instance_name: "R2Access", loot_room_name: None, start_date_name: None, duration_days: None, last_visit_name: None, fallback_content: "isles", return_shard_name: "isles"},
    DungeonCommandMapping {content_name: "remorse", shard_name: Some("isles"), instance_name: "R2Access", loot_room_name: None, start_date_name: None, duration_days: None, last_visit_name: None, fallback_content: "isles", return_shard_name: "isles"},
    DungeonCommandMapping {content_name: "rush", shard_name: Some("rush"), instance_name: "InstanceRush", loot_room_name: Some("LootroomRush"), start_date_name: None, duration_days: None, last_visit_name: None, fallback_content: "isles", return_shard_name: "isles"},
    DungeonCommandMapping {content_name: "depths", shard_name: Some("depths"), instance_name: "InstanceDepths", loot_room_name: Some("LootroomDepths"), start_date_name: None, duration_days: None, last_visit_name: None, fallback_content: "isles", return_shard_name: "isles"},


    // SKT - special case, should probably be split into story and normal versions; otherwise, there's no good way to send players to ring outside the story version
    DungeonCommandMapping {content_name: "skt", shard_name: Some("skt"), instance_name: "InstanceSKT", loot_room_name: Some("DSKTChests"), start_date_name: Some("StartDateSKT"), duration_days: Some(7), last_visit_name: Some("LastVisitSKT"), fallback_content: "isles", return_shard_name: "isles"},


    // Ring overworld/quest instances
    DungeonCommandMapping {content_name: "ring", shard_name: Some("ring"), instance_name: "InstanceRing", loot_room_name: None, start_date_name: None, duration_days: Some(-14), last_visit_name: Some("LastVisitRing"), fallback_content: "ring", return_shard_name: "ring"},
    DungeonCommandMapping {content_name: "ringquests", shard_name: Some("ring"), instance_name: "InstanceRing", loot_room_name: None, start_date_name: None, duration_days: Some(-14), last_visit_name: Some("LastVisitRing"), fallback_content: "ring", return_shard_name: "ring"},
    DungeonCommandMapping {content_name: "land_of_storms", shard_name: Some("ring"), instance_name: "InstanceRing", loot_room_name: None, start_date_name: None, duration_days: Some(-14), last_visit_name: Some("LastVisitRing"), fallback_content: "ring", return_shard_name: "ring"},

    // Ring persistent content
    DungeonCommandMapping {content_name: "blue", shard_name: Some("blue"), instance_name: "InstanceBlue", loot_room_name: Some("LootRoomBlue"), start_date_name: Some("StartDateBlue"), duration_days: Some(21), last_visit_name: Some("LastVisitBlue"), fallback_content: "ring", return_shard_name: "ring"},
    DungeonCommandMapping {content_name: "brown", shard_name: Some("brown"), instance_name: "InstanceBrown", loot_room_name: Some("LootRoomBrown"), start_date_name: Some("StartDateBrown"), duration_days: Some(21), last_visit_name: Some("LastVisitBrown"), fallback_content: "ring", return_shard_name: "ring"},
    DungeonCommandMapping {content_name: "indigo", shard_name: Some("indigo"), instance_name: "InstanceIndigo", loot_room_name: Some("LootRoomIndigo"), start_date_name: Some("StartDateIndigo"), duration_days: Some(21), last_visit_name: Some("LastVisitIndigo"), fallback_content: "ring", return_shard_name: "ring"},
    DungeonCommandMapping {content_name: "fortune", shard_name: Some("fortune"), instance_name: "InstanceFortune", loot_room_name: Some("LootRoomFortune"), start_date_name: Some("StartDateFortune"), duration_days: Some(21), last_visit_name: Some("LastVisitFortune"), fallback_content: "ring", return_shard_name: "ring"},
    DungeonCommandMapping {content_name: "hexfall", shard_name: Some("hexfall"), instance_name: "InstanceHexfall", loot_room_name: Some("LootRoomHexfall"), start_date_name: Some("StartDateHexfall"), duration_days: Some(21), last_visit_name: Some("LastVisitHexfall"), fallback_content: "ring", return_shard_name: "ring"},

    // Ring ephemeral content
    DungeonCommandMapping {content_name: "ruin", shard_name: Some("ruin"), instance_name: "InstanceRuin", loot_room_name: Some("LootRoomRuin"), start_date_name: None, duration_days: None, last_visit_name: None, fallback_content: "ring", return_shard_name: "ring"},
    DungeonCommandMapping {content_name: "portal", shard_name: Some("portal"), instance_name: "InstancePortal", loot_room_name: Some("LootRoomPortal"), start_date_name: None, duration_days: None, last_visit_name: None, fallback_content: "ring", return_shard_name: "ring"},
    DungeonCommandMapping {content_name: "gallery", shard_name: Some("gallery"), instance_name: "InstanceGallery", loot_room_name: Some("LootRoomGallery"), start_date_name: None, duration_days: None, last_visit_name: None, fallback_content: "ring", return_shard_name: "ring"},
    DungeonCommandMapping {content_name: "godspore", shard_name: Some("ring"), instance_name: "InstanceGodspore", loot_room_name: Some("LootRoomGodspore"), start_date_name: None, duration_days: None, last_visit_name: None, fallback_content: "ring", return_shard_name: "ring"},
    DungeonCommandMapping {content_name: "zenith", shard_name: Some("zenith"), instance_name: "InstanceZenith", loot_room_name: Some("LootRoomZenith"), start_date_name: None, duration_days: None, last_visit_name: None, fallback_content: "ring", return_shard_name: "ring"},
    DungeonCommandMapping {content_name: "skr", shard_name: Some("ring"), instance_name: "DR3Access", loot_room_name: None, start_date_name: None, duration_days: None, last_visit_name: None, fallback_content: "ring", return_shard_name: "ring"},
    DungeonCommandMapping {content_name: "ampedcoven", shard_name: Some("ring"), instance_name: "DR3Access", loot_room_name: None, start_date_name: None, duration_days: None, last_visit_name: None, fallback_content: "ring", return_shard_name: "ring"},
    DungeonCommandMapping {content_name: "intruder", shard_name: Some("ring"), instance_name: "DR3Access", loot_room_name: None, start_date_name: None, duration_days: None, last_visit_name: None, fallback_content: "ring", return_shard_name: "ring"},
    DungeonCommandMapping {content_name: "aurora", shard_name: Some("ring"), instance_name: "DR3Access", loot_room_name: None, start_date_name: None, duration_days: None, last_visit_name: None, fallback_content: "ring", return_shard_name: "ring"},
    DungeonCommandMapping {content_name: "rekkengulch", shard_name: Some("ring"), instance_name: "DR3Access", loot_room_name: None, start_date_name: None, duration_days: None, last_visit_name: None, fallback_content: "ring", return_shard_name: "ring"},
];
