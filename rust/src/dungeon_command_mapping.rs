struct DungeonCommandMapping {
    contentName: &'static str,
    shardName: Option<&'static str>,
    accessName: &'static str,
    finishedName: Option<&'static str>,
    startDateName: Option<&'static str>,
    durationDays: Option<i32>,
    lastVisitName: Option<&'static str>,
    fallbackContent: &'static str,
    returnShardName: &'static str,
}

const DUNGEONS: [DungeonCommandMapping; 51] = [
    // Note: Does not contain plots or build shard at this time, since they do not expire.

    // Tutorial (special case)
    DungeonCommandMapping {contentName: "tutorial", shardName: Some("tutorial"), accessName: "InstanceTutorial", finishedName: None, startDateName: Some("StartDateTutorial"), durationDays: Some(7), lastVisitName: None, fallbackContent: "tutorial", returnShardName: "tutorial"},


    // Valley overworld/quest instances - resets your instance number, leaves quest worlds, but keeps you on the same overworld
    DungeonCommandMapping {contentName: "valley", shardName: Some("valley"), accessName: "InstanceValley", finishedName: None, startDateName: None, durationDays: Some(-14), lastVisitName: Some("LastVisitValley"), fallbackContent: "valley", returnShardName: "valley"},
    DungeonCommandMapping {contentName: "valleyquests", shardName: Some("valley"), accessName: "InstanceValley", finishedName: None, startDateName: None, durationDays: Some(-14), lastVisitName: Some("LastVisitValley"), fallbackContent: "valley", returnShardName: "valley"},

    // Valley persistent content
    DungeonCommandMapping {contentName: "labs", shardName: Some("labs"), accessName: "InstanceLabs", finishedName: Some("LootRoomLabs"), startDateName: Some("StartDateLabs"), durationDays: Some(21), lastVisitName: Some("LastVisitLabs"), fallbackContent: "valley", returnShardName: "valley"},
    DungeonCommandMapping {contentName: "white", shardName: Some("white"), accessName: "InstanceWhite", finishedName: Some("LootRoomWhite"), startDateName: Some("StartDateWhite"), durationDays: Some(21), lastVisitName: Some("LastVisitWhite"), fallbackContent: "valley", returnShardName: "valley"},
    DungeonCommandMapping {contentName: "orange", shardName: Some("orange"), accessName: "InstanceOrange", finishedName: Some("LootRoomOrange"), startDateName: Some("StartDateOrange"), durationDays: Some(21), lastVisitName: Some("LastVisitOrange"), fallbackContent: "valley", returnShardName: "valley"},
    DungeonCommandMapping {contentName: "magenta", shardName: Some("magenta"), accessName: "InstanceMagenta", finishedName: Some("LootRoomMagenta"), startDateName: Some("StartDateMagenta"), durationDays: Some(21), lastVisitName: Some("LastVisitMagenta"), fallbackContent: "valley", returnShardName: "valley"},
    DungeonCommandMapping {contentName: "lightblue", shardName: Some("lightblue"), accessName: "InstanceLightBlue", finishedName: Some("LootRoomLightBlue"), startDateName: Some("StartDateLightBlue"), durationDays: Some(21), lastVisitName: Some("LastVisitLightBlue"), fallbackContent: "valley", returnShardName: "valley"},
    DungeonCommandMapping {contentName: "yellow", shardName: Some("yellow"), accessName: "InstanceYellow", finishedName: Some("LootRoomYellow"), startDateName: Some("StartDateYellow"), durationDays: Some(21), lastVisitName: Some("LastVisitYellow"), fallbackContent: "valley", returnShardName: "valley"},
    DungeonCommandMapping {contentName: "willows", shardName: Some("willows"), accessName: "InstanceWillows", finishedName: Some("LootRoomWillows"), startDateName: Some("StartDateWillows"), durationDays: Some(21), lastVisitName: Some("LastVisitWillows"), fallbackContent: "valley", returnShardName: "valley"},
    DungeonCommandMapping {contentName: "reverie", shardName: Some("reverie"), accessName: "InstanceReverie", finishedName: Some("LootRoomReverie"), startDateName: Some("StartDateReverie"), durationDays: Some(21), lastVisitName: Some("LastVisitReverie"), fallbackContent: "valley", returnShardName: "valley"},

    // Valley ephemeral content
    DungeonCommandMapping {contentName: "corridors", shardName: Some("corridors"), accessName: "InstanceCorridors", finishedName: None, startDateName: None, durationDays: None, lastVisitName: None, fallbackContent: "valley", returnShardName: "valley"},
    DungeonCommandMapping {contentName: "azacor", shardName: Some("valley"), accessName: "R1Access", finishedName: None, startDateName: None, durationDays: None, lastVisitName: None, fallbackContent: "valley", returnShardName: "valley"},
    DungeonCommandMapping {contentName: "verdant", shardName: Some("valley"), accessName: "R1Access", finishedName: None, startDateName: None, durationDays: None, lastVisitName: None, fallbackContent: "valley", returnShardName: "valley"},
    DungeonCommandMapping {contentName: "sanctum", shardName: Some("valley"), accessName: "R1Access", finishedName: None, startDateName: None, durationDays: None, lastVisitName: None, fallbackContent: "valley", returnShardName: "valley"},
    DungeonCommandMapping {contentName: "koal", shardName: Some("valley"), accessName: "R1Access", finishedName: None, startDateName: None, durationDays: None, lastVisitName: None, fallbackContent: "valley", returnShardName: "valley"},
    DungeonCommandMapping {contentName: "snowspirit", shardName: Some("valley"), accessName: "R1Access", finishedName: None, startDateName: None, durationDays: None, lastVisitName: None, fallbackContent: "valley", returnShardName: "valley"},


    // Isles overworld/quest instances
    DungeonCommandMapping {contentName: "isles", shardName: Some("isles"), accessName: "InstanceIsles", finishedName: None, startDateName: None, durationDays: Some(-14), lastVisitName: Some("LastVisitIsles"), fallbackContent: "isles", returnShardName: "isles"},
    DungeonCommandMapping {contentName: "islesquests", shardName: Some("isles"), accessName: "InstanceIsles", finishedName: None, startDateName: None, durationDays: Some(-14), lastVisitName: Some("LastVisitIsles"), fallbackContent: "isles", returnShardName: "isles"},

    // Isles persistent content
    DungeonCommandMapping {contentName: "lime", shardName: Some("lime"), accessName: "InstanceLime", finishedName: Some("LootRoomLime"), startDateName: Some("StartDateLime"), durationDays: Some(21), lastVisitName: Some("LastVisitLime"), fallbackContent: "isles", returnShardName: "isles"},
    DungeonCommandMapping {contentName: "pink", shardName: Some("pink"), accessName: "InstancePink", finishedName: Some("LootRoomPink"), startDateName: Some("StartDatePink"), durationDays: Some(21), lastVisitName: Some("LastVisitPink"), fallbackContent: "isles", returnShardName: "isles"},
    DungeonCommandMapping {contentName: "gray", shardName: Some("gray"), accessName: "InstanceGray", finishedName: Some("LootRoomGray"), startDateName: Some("StartDateGray"), durationDays: Some(21), lastVisitName: Some("LastVisitGray"), fallbackContent: "isles", returnShardName: "isles"},
    DungeonCommandMapping {contentName: "lightgray", shardName: Some("lightgray"), accessName: "InstanceLightGray", finishedName: Some("LootRoomLightGray"), startDateName: Some("StartDateLightGray"), durationDays: Some(21), lastVisitName: Some("LastVisitLightGray"), fallbackContent: "isles", returnShardName: "isles"},
    DungeonCommandMapping {contentName: "cyan", shardName: Some("cyan"), accessName: "InstanceCyan", finishedName: Some("LootRoomCyan"), startDateName: Some("StartDateCyan"), durationDays: Some(21), lastVisitName: Some("LastVisitCyan"), fallbackContent: "isles", returnShardName: "isles"},
    DungeonCommandMapping {contentName: "purple", shardName: Some("purple"), accessName: "InstancePurple", finishedName: Some("LootRoomPurple"), startDateName: Some("StartDatePurple"), durationDays: Some(21), lastVisitName: Some("LastVisitPurple"), fallbackContent: "isles", returnShardName: "isles"},
    DungeonCommandMapping {contentName: "teal", shardName: Some("teal"), accessName: "InstanceTeal", finishedName: Some("LootRoomTeal"), startDateName: Some("StartDateTeal"), durationDays: Some(21), lastVisitName: Some("LastVisitTeal"), fallbackContent: "isles", returnShardName: "isles"},
    DungeonCommandMapping {contentName: "shiftingcity", shardName: Some("shiftingcity"), accessName: "InstanceShifting", finishedName: Some("LootRoomShifting"), startDateName: Some("StartDateShifting"), durationDays: Some(21), lastVisitName: Some("LastVisitShifting"), fallbackContent: "isles", returnShardName: "isles"},
    DungeonCommandMapping {contentName: "forum", shardName: Some("forum"), accessName: "InstanceForum", finishedName: Some("LootRoomForum"), startDateName: Some("StartDateForum"), durationDays: Some(21), lastVisitName: Some("LastVisitForum"), fallbackContent: "isles", returnShardName: "isles"},

    // Isles ephemeral content
    DungeonCommandMapping {contentName: "mist", shardName: Some("isles"), accessName: "R2Access", finishedName: None, startDateName: None, durationDays: None, lastVisitName: None, fallbackContent: "isles", returnShardName: "isles"},
    DungeonCommandMapping {contentName: "remorse", shardName: Some("isles"), accessName: "R2Access", finishedName: None, startDateName: None, durationDays: None, lastVisitName: None, fallbackContent: "isles", returnShardName: "isles"},
    DungeonCommandMapping {contentName: "rush", shardName: Some("rush"), accessName: "InstanceRush", finishedName: Some("LootroomRush"), startDateName: None, durationDays: None, lastVisitName: None, fallbackContent: "isles", returnShardName: "isles"},
    DungeonCommandMapping {contentName: "depths", shardName: Some("depths"), accessName: "InstanceDepths", finishedName: Some("LootroomDepths"), startDateName: None, durationDays: None, lastVisitName: None, fallbackContent: "isles", returnShardName: "isles"},


    // SKT - special case, should probably be split into story and normal versions; otherwise, there's no good way to send players to ring outside the story version
    DungeonCommandMapping {contentName: "skt", shardName: Some("skt"), accessName: "InstanceSKT", finishedName: Some("DSKTChests"), startDateName: Some("StartDateSKT"), durationDays: Some(7), lastVisitName: Some("LastVisitSKT"), fallbackContent: "isles", returnShardName: "isles"},


    // Ring overworld/quest instances
    DungeonCommandMapping {contentName: "ring", shardName: Some("ring"), accessName: "InstanceRing", finishedName: None, startDateName: None, durationDays: Some(-14), lastVisitName: Some("LastVisitRing"), fallbackContent: "ring", returnShardName: "ring"},
    DungeonCommandMapping {contentName: "ringquests", shardName: Some("ring"), accessName: "InstanceRing", finishedName: None, startDateName: None, durationDays: Some(-14), lastVisitName: Some("LastVisitRing"), fallbackContent: "ring", returnShardName: "ring"},
    DungeonCommandMapping {contentName: "land_of_storms", shardName: Some("ring"), accessName: "InstanceRing", finishedName: None, startDateName: None, durationDays: Some(-14), lastVisitName: Some("LastVisitRing"), fallbackContent: "ring", returnShardName: "ring"},

    // Ring persistent content
    DungeonCommandMapping {contentName: "blue", shardName: Some("blue"), accessName: "InstanceBlue", finishedName: Some("LootRoomBlue"), startDateName: Some("StartDateBlue"), durationDays: Some(21), lastVisitName: Some("LastVisitBlue"), fallbackContent: "ring", returnShardName: "ring"},
    DungeonCommandMapping {contentName: "brown", shardName: Some("brown"), accessName: "InstanceBrown", finishedName: Some("LootRoomBrown"), startDateName: Some("StartDateBrown"), durationDays: Some(21), lastVisitName: Some("LastVisitBrown"), fallbackContent: "ring", returnShardName: "ring"},
    DungeonCommandMapping {contentName: "indigo", shardName: Some("indigo"), accessName: "InstanceIndigo", finishedName: Some("LootRoomIndigo"), startDateName: Some("StartDateIndigo"), durationDays: Some(21), lastVisitName: Some("LastVisitIndigo"), fallbackContent: "ring", returnShardName: "ring"},
    DungeonCommandMapping {contentName: "fortune", shardName: Some("fortune"), accessName: "InstanceFortune", finishedName: Some("LootRoomFortune"), startDateName: Some("StartDateFortune"), durationDays: Some(21), lastVisitName: Some("LastVisitFortune"), fallbackContent: "ring", returnShardName: "ring"},
    DungeonCommandMapping {contentName: "hexfall", shardName: Some("hexfall"), accessName: "InstanceHexfall", finishedName: Some("LootRoomHexfall"), startDateName: Some("StartDateHexfall"), durationDays: Some(21), lastVisitName: Some("LastVisitHexfall"), fallbackContent: "ring", returnShardName: "ring"},

    // Ring ephemeral content
    DungeonCommandMapping {contentName: "ruin", shardName: Some("ruin"), accessName: "InstanceRuin", finishedName: Some("LootRoomRuin"), startDateName: None, durationDays: None, lastVisitName: None, fallbackContent: "ring", returnShardName: "ring"},
    DungeonCommandMapping {contentName: "portal", shardName: Some("portal"), accessName: "InstancePortal", finishedName: Some("LootRoomPortal"), startDateName: None, durationDays: None, lastVisitName: None, fallbackContent: "ring", returnShardName: "ring"},
    DungeonCommandMapping {contentName: "gallery", shardName: Some("gallery"), accessName: "InstanceGallery", finishedName: Some("LootRoomGallery"), startDateName: None, durationDays: None, lastVisitName: None, fallbackContent: "ring", returnShardName: "ring"},
    DungeonCommandMapping {contentName: "godspore", shardName: Some("ring"), accessName: "InstanceGodspore", finishedName: Some("LootRoomGodspore"), startDateName: None, durationDays: None, lastVisitName: None, fallbackContent: "ring", returnShardName: "ring"},
    DungeonCommandMapping {contentName: "zenith", shardName: Some("zenith"), accessName: "InstanceZenith", finishedName: Some("LootRoomZenith"), startDateName: None, durationDays: None, lastVisitName: None, fallbackContent: "ring", returnShardName: "ring"},
    DungeonCommandMapping {contentName: "skr", shardName: Some("ring"), accessName: "DR3Access", finishedName: None, startDateName: None, durationDays: None, lastVisitName: None, fallbackContent: "ring", returnShardName: "ring"},
    DungeonCommandMapping {contentName: "ampedcoven", shardName: Some("ring"), accessName: "DR3Access", finishedName: None, startDateName: None, durationDays: None, lastVisitName: None, fallbackContent: "ring", returnShardName: "ring"},
    DungeonCommandMapping {contentName: "intruder", shardName: Some("ring"), accessName: "DR3Access", finishedName: None, startDateName: None, durationDays: None, lastVisitName: None, fallbackContent: "ring", returnShardName: "ring"},
    DungeonCommandMapping {contentName: "aurora", shardName: Some("ring"), accessName: "DR3Access", finishedName: None, startDateName: None, durationDays: None, lastVisitName: None, fallbackContent: "ring", returnShardName: "ring"},
    DungeonCommandMapping {contentName: "rekkengulch", shardName: Some("ring"), accessName: "DR3Access", finishedName: None, startDateName: None, durationDays: None, lastVisitName: None, fallbackContent: "ring", returnShardName: "ring"},
];

