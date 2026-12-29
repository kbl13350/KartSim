/** Lobby and multiplayer interface translations, including original menu fallbacks. */
export const lobbyTranslations: Record<string, readonly [string, string]> = {
  "该车辆已关闭，请重新打开选择赛车或车库并更换车辆。": [
    "This kart is disabled. Reopen Kart Selection or the Garage to choose another kart.",
    "이 카트는 이용할 수 없습니다. 카트 선택 또는 차고를 다시 열어 다른 카트를 선택하세요."],
  "死斗": ["Deathmatch", "데스매치"],
  "8人 · 红蓝4对4撞落计分": ["8 players · red vs blue knockouts", "8인 · 레드 대 블루 추락 점수전"],
  "等待8人，红蓝各4人": ["Waiting for 8 · 4 per team", "8인 대기 · 팀당 4명"],
  "死斗模式需要8名玩家，红蓝两队各4人。": ["Deathmatch needs eight players: four on red and four on blue.", "데스매치는 레드팀 4명과 블루팀 4명, 총 8명이 필요합니다."],
  "全部随机（死斗模式限定5张）": ["Random (5 Deathmatch arenas)", "랜덤 (데스매치 전용 5개 경기장)"],
  "死斗模式玩法说明": ["Deathmatch rules", "데스매치 규칙"],
  "红蓝各4人，把对手撞落赛道得分。先到20分或180秒结束，3秒后复活，复活保护2秒；这些时限与分数为Web重建规则。原版createSpeed1暂按当前标准速度频道运行。": ["Two teams of four score by knocking opponents off the arena. First to 20 points or 180 seconds; respawn after 3 seconds with 2 seconds of protection. These scores and timings are reconstructed Web rules. The original createSpeed1 currently uses the standard speed channel.", "4명씩 두 팀으로 상대를 경기장 밖으로 밀어 점수를 얻습니다. 20점 도달 또는 180초에 종료하며, 3초 후 부활하고 2초간 보호됩니다. 점수와 시간은 웹 복원 규칙입니다. 원본 createSpeed1은 현재 표준 속도 채널을 사용합니다."],
  "该操作仅限死斗模式。": ["This action is only available in Deathmatch.", "데스매치에서만 가능한 동작입니다."],
  "死斗模式按撞落积分和比赛时间结算。": ["Deathmatch ends by knockout score and time.", "데스매치는 추락 점수와 경기 시간으로 정산됩니다."],
  "撞击目标已离开或无法被撞击。": ["The target has left or cannot be hit.", "대상이 떠났거나 충돌할 수 없습니다."],
  "正在同步撞击位置，请稍候。": ["Synchronizing contact positions. Please wait.", "충돌 위치 동기화 중입니다. 잠시 기다려 주세요."],
  "撞击仍在冷却中。": ["Contact is still on cooldown.", "충돌 재사용 대기 중입니다."],
  "复活状态已变化，正在重新同步。": ["Respawn state changed; synchronizing again.", "부활 상태가 변경되어 다시 동기화합니다."],
  "车辆尚未坠落。": ["The kart has not fallen.", "카트가 아직 추락하지 않았습니다."],
  "勇者组队竞速赛": ["Brave Team Speed", "데드레이싱 팀전"],
  "勇者": ["Brave", "데드레이싱"],
  "四人以上 · 两队相向竞速": ["4+ racers · opposing directions", "4인 이상 · 양 팀 역방향 레이싱"],
  "至少4人，人数均等": ["4+ · equal teams", "4인 이상 · 팀 균형"],
  "勇者模式至少需要四名玩家，且红蓝两队人数相等。": ["Brave mode requires at least four racers and equally sized red and blue teams.", "데드레이싱는 4명 이상이 필요하며 레드팀과 블루팀 인원이 같아야 합니다."],
  "勇者模式需要红蓝两队人数相等，每队至少两人。": ["Brave mode requires equally sized red and blue teams, with at least two racers per team.", "데드레이싱는 팀당 2명 이상이 필요하며 레드팀과 블루팀 인원이 같아야 합니다."],
  "命运之桥（勇者模式）": ["Bridge of Fate (Brave mode)", "운명의 다리 (데드레이싱)"],
  "勇者模式冻结参数无效。": ["Invalid frozen Brave mode rules.", "데드레이싱 확정 규칙이 유효하지 않습니다."],
  "开发者": ["Developer", "개발자"],
  "大厅": [
    "Lobby",
    "로비"
  ],
  "快速进入": [
    "Quick entry",
    "빠른 입장"
  ],
  "快速进入设置": [
    "Quick entry settings",
    "빠른 입장 설정"
  ],
  "AI 大赛": [
    "AI Tournament",
    "AI 대회"
  ],
  "AI 训练室": [
    "AI Training Room",
    "AI 훈련실"
  ],
  "卡丁城": [
    "Kart City",
    "카트 시티"
  ],
  "竞速个人赛": [
    "Solo Speed",
    "스피드 개인전"
  ],
  "无限加速个人赛": [
    "Infinite Boost Solo",
    "무한 부스터 개인전"
  ],
  "计时挑战赛": [
    "Time Attack",
    "타임어택"
  ],
  "赛道对决": [
    "Track Duel",
    "트랙 대결"
  ],
  "竞速组队赛": [
    "Team Speed",
    "스피드 팀전"
  ],
  "无限加速组队赛": [
    "Infinite Boost Teams",
    "무한 부스터 팀전"
  ],
  "个人道具赛": [
    "Solo Item",
    "아이템 개인전"
  ],
  "组队道具赛": [
    "Team Item",
    "아이템 팀전"
  ],
  "抓地模式": [
    "Grip Mode",
    "그립 모드"
  ],
  "幽灵模式": [
    "Ghost Mode",
    "고스트 모드"
  ],
  "挡人模式": [
    "Blocker Mode",
    "블로커 모드"
  ],
  "巨人模式": [
    "Giant Mode",
    "자이언트 모드"
  ],
  "个人 RP 竞速": ["Solo RP Speed", "복불복 스피드 개인전"],
  "个人 RP 道具": ["Solo RP Item", "복불복 아이템 개인전"],
  "RP道具": ["RP Item", "복불복 아이템"],
  "随机赛车和飞宠 · 13 张图": ["Random kart and flying pet · 13 tracks", "랜덤 카트와 플라잉펫 · 트랙 13개"],
  "随机赛车和装备 · 10 张图": ["Random kart and equipment · 10 tracks", "랜덤 카트와 장비 · 트랙 10개"],
  "本局装备 · {items}": ["Race equipment · {items}", "이번 경기 장비 · {items}"],
  "本期个人 RP 赛开放时间为 12 月 24 日 06:00 至 1 月 7 日 05:59（北京时间）": [
    "Solo RP runs from Dec 24 at 06:00 to Jan 7 at 05:59 (UTC+8).",
    "복불복 개인전은 12월 24일 06:00부터 1월 7일 05:59까지 열립니다 (UTC+8)."
  ],
  "RP 随机 · {count} 张": ["RP Random · {count} tracks", "복불복 랜덤 · 트랙 {count}개"],
  "公开": ["Public", "공개"],
  "加密": ["Locked", "비밀"],
  "开放中": ["Open", "진행 중"],
  "赛季成绩": ["Season stats", "시즌 기록"],
  "赛季排名": ["Season ranking", "시즌 순위"],
  "参赛次数": ["Races", "참가 횟수"],
  "完赛次数": ["Finishes", "완주 횟수"],
  "最高分数": ["Best score", "최고 점수"],
  "当前等级奖励": ["Current tier rewards", "현재 등급 보상"],
  "下一级奖励": ["Next tier rewards", "다음 등급 보상"],
  "达成奖励": ["Tier milestone rewards", "등급 달성 보상"],
  "前 {0}%": ["Top {0}%", "상위 {0}%"],
  "暂无排名": ["Unranked", "순위 없음"],
  "赛季已结束": ["Season ended", "시즌 종료"],
  "暂未开放": ["Closed", "진행 전"],
  "赛季时间": ["Season", "시즌 기간"],
  "每日开放": ["Daily hours", "매일 진행 시간"],
  "奖励领取时间": ["Claim period", "보상 수령 기간"],
  "当前赛季": ["Current season", "현재 시즌"],
  "上一赛季": ["Last season", "지난 시즌"],
  "切换赛季": ["Switch season", "시즌 전환"],
  "前100名": ["Top 100", "상위 100명"],
  "赛道练习": ["Track practice", "트랙 연습"],
  "我的道具": ["My items", "내 아이템"],
  "等级赛奖励一览": ["Tier rewards", "등급전 보상"],
  "开始匹配": ["Find race", "매칭 시작"],
  "取消匹配": ["Cancel", "매칭 취소"],
  "匹配人数": ["Riders", "참가 인원"],
  "正在匹配": ["Finding a race", "매칭 중"],
  "正在恢复匹配状态…": ["Reconnecting to the queue…", "매칭 상태 확인 중…"],
  "定级中": ["In placement", "배치 중"],
  "尚未定级": ["Unranked", "등급 없음"],
  "定级赛": ["Placement races", "배치 경기"],
  "轮换模式": ["Rotation", "로테이션 모드"],
  "其他玩法": ["Other modes", "기타 모드"],
  "周一": ["Mon", "월"],
  "周二": ["Tue", "화"],
  "周三": ["Wed", "수"],
  "周四": ["Thu", "목"],
  "周五": ["Fri", "금"],
  "周六": ["Sat", "토"],
  "周日": ["Sun", "일"],
  "双人模式 竞速赛": ["Duo Speed", "스피드 듀오"],
  "双人模式 道具赛": ["Duo Item", "아이템 듀오"],
  "个人 / 团体": ["Solo / Team", "개인 / 팀"],
  "模式信息": ["Mode info", "모드 정보"],
  "黄铜": ["Bronze", "브론즈"],
  "铂金": ["Platinum", "플래티넘"],
  "钻石": ["Diamond", "다이아몬드"],
  "王者": ["Legend", "레전드"],
  "约定": ["Promise", "약속"],
  "心愿": ["Wishes", "소원"],
  "还需在线 {0} 分钟": ["Play for {0} more min", "{0}분 더 접속"],
  "可领取": ["Ready to claim", "수령 가능"],
  "已领取": ["Claimed", "수령 완료"],
  "赛季奖励": ["Season rewards", "시즌 보상"],
  "个人竞速等级赛": ["Solo Speed League", "스피드 개인 등급전"],
  "个人道具等级赛": ["Solo Item League", "아이템 개인 등급전"],
  "8 人匹配 · 赛季排名": ["8-rider matchmaking · Seasonal ranks", "8인 매칭 · 시즌 순위"],
  "RP竞速": [
    "RP Racing",
    "RP 레이싱"
  ],
  "{title}暂未开放": [
    "{title} is not available yet",
    "{title}은(는) 아직 이용할 수 없습니다"
  ],
  "{title}（暂未开放）": [
    "{title} (coming soon)",
    "{title} (출시 예정)"
  ],
  "{title}（{subtitle}）": [
    "{title} ({subtitle})",
    "{title} ({subtitle})"
  ],
  "选择显示在大厅左侧的模式（最多 {count} 个）": [
    "Choose up to {count} lobby shortcuts",
    "로비에 표시할 모드를 선택하세요 (최대 {count}개)"
  ],
  "完成": [
    "Done",
    "완료"
  ],
  "恢复默认": [
    "Restore defaults",
    "기본값 복원"
  ],
  "宣传图 {index}": [
    "Promotion {index}",
    "프로모션 {index}"
  ],
  "宣传": [
    "Promotion",
    "프로모션"
  ],
  "活动宣传图": [
    "Event promotion",
    "이벤트 안내"
  ],
  "敬请期待": [
    "Stay tuned",
    "기대해 주세요"
  ],
  "即将推出": [
    "Coming soon",
    "출시 예정"
  ],
  "网页版 · 浏览器直接玩": [
    "Web edition · Play in your browser",
    "웹 버전 · 브라우저에서 바로 플레이"
  ],
  "加入QQ 群": [
    "Join our QQ group",
    "QQ 그룹 참여"
  ],
  "和车友一起交流": [
    "Meet other racers",
    "다른 라이더들과 함께 이야기해요"
  ],
  "经验 {value}": [
    "EXP {value}",
    "경험치 {value}"
  ],
  "账号信息": [
    "Account info",
    "계정 정보"
  ],
  "点券": [
    "Coupons",
    "포인트"
  ],
  "金币": [
    "Lucci",
    "루찌"
  ],
  "K币": [
    "K-Coins",
    "K코인"
  ],
  "竞速赛": [
    "Speed",
    "스피드전"
  ],
  "道具赛": [
    "Item",
    "아이템전"
  ],
  "竞速自订": [
    "Custom Speed",
    "커스텀 스피드전"
  ],
  "无限加速赛": [
    "Infinite Boost",
    "무한 부스터전"
  ],
  "个人": [
    "Solo",
    "개인"
  ],
  "团体": [
    "Team",
    "팀"
  ],
  "组队": [
    "Team",
    "팀"
  ],
  "无限": [
    "Infinite",
    "무한"
  ],
  "一般/无限": [
    "Normal / Infinite",
    "일반 / 무한"
  ],
  "个人赛/团体赛": [
    "Solo / Team",
    "개인전 / 팀전"
  ],
  "个人/团体": [
    "Solo / Team",
    "개인 / 팀"
  ],
  "标准/无限": [
    "Normal / Infinite",
    "일반 / 무한"
  ],
  "五人以上": [
    "5+ racers",
    "5명 이상"
  ],
  "50人乱斗": [
    "50-Racer Brawl",
    "50인 난투"
  ],
  "个人/AI补位": [
    "Solo / AI fill",
    "개인 / AI 참가"
  ],
  "开放世界 · 自由驾驶": [
    "Open world · Free drive",
    "오픈 월드 · 자유 주행"
  ],
  "个人赛": [
    "Solo",
    "개인전"
  ],
  "团体赛": [
    "Team",
    "팀전"
  ],
  "无限个人": [
    "Infinite Solo",
    "무한 개인전"
  ],
  "无限团体": [
    "Infinite Team",
    "무한 팀전"
  ],
  "抓地": [
    "Grip",
    "그립"
  ],
  "幽灵": [
    "Ghost",
    "고스트"
  ],
  "挡人": [
    "Blocker",
    "블로커"
  ],
  "巨人": [
    "Giant",
    "자이언트"
  ],
  "乱斗": [
    "Brawl",
    "난투"
  ],
  "{team}{mode}": [
    "{team} {mode}",
    "{mode} {team}"
  ],
  "{team}{mode}无限": [
    "Infinite {team} {mode}",
    "무한 {mode} {team}"
  ],
  "多人游戏": [
    "Multiplayer",
    "멀티플레이"
  ],
  "游戏中": [
    "Racing",
    "경기 중"
  ],
  "准备中": [
    "Waiting",
    "대기 중"
  ],
  "随机赛道资源不可用": [
    "Random tracks unavailable",
    "랜덤 트랙 리소스 없음"
  ],
  "赛道资源不可用": [
    "Track unavailable",
    "트랙 리소스 없음"
  ],
  "未选择赛道": [
    "No track selected",
    "트랙 미선택"
  ],
  "随机赛道": [
    "Random track",
    "랜덤 트랙"
  ],
  "{filter}筛选（{state}）": [
    "{filter} filter ({state})",
    "{filter} 필터 ({state})"
  ],
  "已勾选": [
    "selected",
    "선택됨"
  ],
  "未勾选": [
    "not selected",
    "선택 안 됨"
  ],
  "模式": [
    "Mode",
    "모드"
  ],
  "房间名称": [
    "Room name",
    "방 이름"
  ],
  "赛道名称": [
    "Track name",
    "트랙 이름"
  ],
  "房间人数": [
    "Players",
    "인원"
  ],
  "未命名房间": [
    "Untitled room",
    "이름 없는 방"
  ],
  "加入 {room}": [
    "Join {room}",
    "{room} 입장"
  ],
  "加入 {room}（游戏中）": [
    "Join {room} (racing)",
    "{room} 입장 (경기 중)"
  ],
  "正在连接房间服务…": [
    "Connecting to room service…",
    "방 서비스에 연결 중…"
  ],
  "正在读取房间…": [
    "Loading rooms…",
    "방 목록 불러오는 중…"
  ],
  "当前筛选条件下没有房间，可以调整筛选或翻页查看": [
    "No matching rooms. Change the filters or page.",
    "조건에 맞는 방이 없습니다. 필터나 페이지를 바꿔 보세요."
  ],
  "暂无房间，点击「创建房间」邀请其他玩家吧": [
    "No rooms yet. Create a room and invite other racers.",
    "방이 없습니다. 방을 만들고 다른 라이더를 초대하세요."
  ],
  "创建房间": [
    "Create room",
    "방 만들기"
  ],
  "快速开始": [
    "Quick start",
    "빠른 시작"
  ],
  "快速开始（F5）": [
    "Quick start (F5)",
    "빠른 시작 (F5)"
  ],
  "房间选项": [
    "Room options",
    "방 옵션"
  ],
  "{count} 人": [
    "{count} players",
    "{count}명"
  ],
  "正在读取地图列表…": [
    "Loading maps…",
    "맵 목록 불러오는 중…"
  ],
  "社区共有 {count} 张地图。": [
    "{count} community maps.",
    "커뮤니티 맵 {count}개."
  ],
  "社区共有 {count} 张地图；登录后可以发布自己的地图。": [
    "{count} community maps. Sign in to publish your own.",
    "커뮤니티 맵 {count}개. 로그인하면 내 맵을 게시할 수 있습니다."
  ],
  "连不上服务器，只显示本机草稿。": [
    "Server unavailable. Showing local drafts.",
    "서버에 연결할 수 없어 로컬 초안만 표시합니다."
  ],
  "草稿": [
    "Draft",
    "초안"
  ],
  "本机": [
    "Local",
    "로컬"
  ],
  "道具箱 {count} 个（竞速、道具赛都能用）": [
    "{count} item boxes (Speed and Item modes)",
    "아이템 박스 {count}개 (스피드전 / 아이템전)"
  ],
  "没有道具箱（只能竞速）": [
    "No item boxes (Speed mode only)",
    "아이템 박스 없음 (스피드전 전용)"
  ],
  "作者：{author}　　主题：{theme}": [
    "Author: {author} · Theme: {theme}",
    "제작자: {author} · 테마: {theme}"
  ],
  "我（本机草稿）": [
    "Me (local draft)",
    "나 (로컬 초안)"
  ],
  "未知": [
    "Unknown",
    "알 수 없음"
  ],
  "圈数：{laps}　　难度：{difficulty}": [
    "Laps: {laps} · Difficulty: {difficulty}",
    "랩: {laps} · 난이도: {difficulty}"
  ],
  "大小：{size}　　更新：{date}": [
    "Size: {size} · Updated: {date}",
    "크기: {size} · 수정일: {date}"
  ],
  "点“制作新地图”打开地图工坊，做好后“发布”，大家就能在这里玩到。": [
    "Choose Create map to open the workshop, then publish your map for everyone to play.",
    "맵 만들기로 제작소를 열고 맵을 게시하면 모두가 플레이할 수 있습니다."
  ],
  "本机草稿只有你能玩；在地图工坊里“发布”后，所有人都能在这里和多人竞速房里玩到。": [
    "Local drafts are private. Publish in the workshop to share them here and in multiplayer races.",
    "로컬 초안은 나만 플레이할 수 있습니다. 제작소에서 게시하면 다른 라이더도 여기와 멀티플레이에서 즐길 수 있습니다."
  ],
  "多人游戏里建竞速房（有道具箱的地图也可以建道具房），在“选择赛道”里搜索地图名字就能和大家一起玩。": [
    "Create a multiplayer Speed room, or an Item room for maps with item boxes. Search the map name in Choose track.",
    "멀티플레이 스피드 방을 만들고 트랙 선택에서 맵 이름을 검색하세요. 아이템 박스가 있으면 아이템 방에서도 플레이할 수 있습니다."
  ],
  "全部地图": [
    "All maps",
    "모든 맵"
  ],
  "我的地图": [
    "My maps",
    "내 맵"
  ],
  "社区地图": [
    "Community maps",
    "커뮤니티 맵"
  ],
  "还没有人发布地图。|点右下角“制作新地图”，做第一张吧！": [
    "No maps published yet.|Choose Create map to make the first one!",
    "아직 게시된 맵이 없습니다.|맵 만들기로 첫 맵을 만들어 보세요!"
  ],
  "你还没有地图。|点“制作新地图”打开地图工坊。": [
    "You have no maps yet.|Choose Create map to open the workshop.",
    "아직 내 맵이 없습니다.|맵 만들기로 제작소를 여세요."
  ],
  "正在读取卡片…": [
    "Loading preview…",
    "미리보기 불러오는 중…"
  ],
  "开始计时赛": [
    "Start Time Attack",
    "타임어택 시작"
  ],
  "在地图工坊修改": [
    "Edit in workshop",
    "제작소에서 수정"
  ],
  "用地图工坊打开": [
    "Open in workshop",
    "제작소에서 열기"
  ],
  "删除草稿": [
    "Delete draft",
    "초안 삭제"
  ],
  "下架": [
    "Unpublish",
    "게시 취소"
  ],
  "下架地图": [
    "Unpublish map",
    "맵 게시 취소"
  ],
  "制作新地图": [
    "Create map",
    "맵 만들기"
  ],
  "刷新": [
    "Refresh",
    "새로고침"
  ],
  "删除本机草稿“{name}”？|地图工坊里的这张草稿也会删除。": [
    "Delete local draft “{name}”?|It will also be removed from the workshop.",
    "로컬 초안 “{name}”을(를) 삭제할까요?|제작소에서도 이 초안이 삭제됩니다."
  ],
  "下架“{name}”？|服务器上的地图会被删除，别人再也玩不到；本机草稿不受影响。": [
    "Unpublish “{name}”?|It will be removed from the server. Your local draft will remain.",
    "“{name}” 게시를 취소할까요?|서버에서 삭제되어 다른 사람은 플레이할 수 없습니다. 로컬 초안은 유지됩니다."
  ],
  "请先登录。": [
    "Please sign in first.",
    "먼저 로그인하세요."
  ],
  "草稿已删除。": [
    "Draft deleted.",
    "초안을 삭제했습니다."
  ],
  "地图已下架。": [
    "Map unpublished.",
    "맵 게시를 취소했습니다."
  ],
  "{title}失败：{error}": [
    "{title} failed: {error}",
    "{title} 실패: {error}"
  ],
  "北欧": [
    "Northern Europe",
    "북유럽"
  ],
  "童话": [
    "Fairy Tale",
    "동화"
  ],
  "月光": [
    "Moonhill",
    "문힐시티"
  ],
  "中国": [
    "China",
    "차이나"
  ],
  "城堡": [
    "Castle",
    "성"
  ],
  "妖精": [
    "Fairy",
    "요정"
  ],
  "世界赛": [
    "World Championship",
    "월드 챔피언십"
  ],
  "布罗迪": [
    "Brodi",
    "브로디"
  ],
  "公园": [
    "Park",
    "공원"
  ],
  "海滨": [
    "Beach",
    "해변"
  ],
  "世界": [
    "World",
    "월드"
  ],
  "尼莫": [
    "Nemo",
    "네모"
  ],
  "剑": [
    "Sword",
    "검"
  ],
  "神殿": [
    "Temple",
    "신전"
  ],
  "深渊": [
    "Abyss",
    "어비스"
  ],
  "卡美洛": [
    "Camelot",
    "카멜롯"
  ],
  "封神": [
    "Fengshen",
    "봉신"
  ],
  "蒸汽": [
    "Steam",
    "스팀"
  ],
  "欢迎，{value}": [
    "Welcome, {value}",
    "환영합니다, {value}"
  ],
  "进入多人大厅": [
    "Enter multiplayer lobby",
    "멀티플레이 로비 입장"
  ],
  "修改昵称": [
    "Change nickname",
    "닉네임 변경"
  ],
  "退出账号": [
    "Sign out",
    "로그아웃"
  ],
  "返回车库/单人游戏": [
    "Back to garage / single player",
    "차고 / 싱글 플레이로 돌아가기"
  ],
  "打开邀请码管理后台": [
    "Manage invitation codes",
    "초대 코드 관리 열기"
  ],
  "昵称已更新": [
    "Nickname updated",
    "닉네임이 변경되었습니다"
  ],
  "多人游戏账号": [
    "Multiplayer account",
    "멀티플레이 계정"
  ],
  "账号名（3–24 位字母、数字或下划线）": [
    "Account name (3–24 letters, digits or underscores)",
    "계정 이름 (영문, 숫자, 밑줄 3–24자)"
  ],
  "游戏昵称（1–16 字）": [
    "Nickname (1–16 characters)",
    "게임 닉네임 (1–16자)"
  ],
  "游戏昵称（注册时填写）": [
    "Nickname (for registration)",
    "게임 닉네임 (가입 시 입력)"
  ],
  "密码（至少 8 位）": [
    "Password (at least 8 characters)",
    "비밀번호 (최소 8자)"
  ],
  "密码（至少 12 位）": [
    "Password (at least 12 characters)",
    "비밀번호 (최소 12자)"
  ],
  "再次输入密码": [
    "Enter password again",
    "비밀번호 다시 입력"
  ],
  "邀请码（可不填）": [
    "Invitation code (optional)",
    "초대 코드 (선택 사항)"
  ],
  "正在检查联机服务…": [
    "Checking online services…",
    "온라인 서비스 확인 중…"
  ],
  "账号服务暂不可用": [
    "Account service unavailable",
    "계정 서비스를 이용할 수 없습니다"
  ],
  "联机后端尚未更新到跨域账号版本。": [
    "The server has not been updated to support cross-origin accounts.",
    "서버가 교차 출처 계정을 지원하는 버전으로 업데이트되지 않았습니다."
  ],
  "联机后端尚未更新到账号版本。": [
    "The server has not been updated to support accounts.",
    "서버가 계정을 지원하는 버전으로 업데이트되지 않았습니다."
  ],
  "联机前后端地址配置不匹配，请联系站点管理员。": [
    "Client and server addresses do not match. Please contact the site administrator.",
    "클라이언트와 서버 주소 설정이 일치하지 않습니다. 사이트 관리자에게 문의하세요."
  ],
  "账号名须为 3–24 位字母、数字或下划线；昵称 1–16 字；密码至少 8 位。": [
    "Account name: 3–24 letters, digits or underscores; nickname: 1–16 characters; password: at least 8 characters.",
    "계정 이름은 영문, 숫자, 밑줄 3–24자, 닉네임은 1–16자, 비밀번호는 최소 8자여야 합니다."
  ],
  "邀请码无效或已被使用。": [
    "The invitation code is invalid or already used.",
    "초대 코드가 유효하지 않거나 이미 사용되었습니다."
  ],
  "账号名已被使用。": [
    "This account name is already taken.",
    "이미 사용 중인 계정 이름입니다."
  ],
  "昵称已被使用。": [
    "This nickname is already taken.",
    "이미 사용 중인 닉네임입니다."
  ],
  "账号或密码错误。": [
    "Incorrect account name or password.",
    "계정 이름 또는 비밀번호가 올바르지 않습니다."
  ],
  "尝试过于频繁，请稍后再试。": [
    "Too many attempts. Please try again later.",
    "시도 횟수가 너무 많습니다. 잠시 후 다시 시도하세요."
  ],
  "账号服务尚未启用。": [
    "Account services are not enabled yet.",
    "계정 서비스가 아직 활성화되지 않았습니다."
  ],
  "当前服务器已关闭注册，请联系管理员。": [
    "Registration is closed on this server. Please contact the administrator.",
    "이 서버는 가입을 받지 않습니다. 관리자에게 문의하세요."
  ],
  "请先完成新车手注册，领取新手礼包。": [
    "Complete new racer registration and claim your starter pack first.",
    "먼저 신규 라이더 등록을 완료하고 초보자 선물을 받으세요."
  ],
  "装备中有未拥有或已过期的物品，已换回默认装备。": [
    "Unowned or expired equipment was replaced with default equipment.",
    "보유하지 않았거나 만료된 아이템을 기본 장비로 교체했습니다."
  ],
  "余额不足。": [
    "Insufficient funds.",
    "잔액이 부족합니다."
  ],
  "已经永久拥有该物品。": [
    "You already own this item permanently.",
    "이미 영구 보유 중인 아이템입니다."
  ],
  "经验不足，暂时无法购买该物品。": [
    "You need more experience to buy this item.",
    "경험치가 부족하여 이 아이템을 구매할 수 없습니다."
  ],
  "该商品已下架，请刷新商店。": [
    "This item is no longer on sale. Please refresh the shop.",
    "판매가 종료된 상품입니다. 상점을 새로고침하세요."
  ],
  "存储空间已满，请清理后再试。": [
    "Storage is full. Free up some space and try again.",
    "저장 공간이 가득 찼습니다. 공간을 확보한 후 다시 시도하세요."
  ],
  "昵称须为 1–16 字，且不能包含尖括号或控制字符。": [
    "Nicknames must be 1–16 characters with no angle brackets or control characters.",
    "닉네임은 1–16자여야 하며 꺾쇠괄호나 제어 문자를 포함할 수 없습니다."
  ],
  "新手礼包已经领取过了。": [
    "You have already claimed the starter pack.",
    "이미 초보자 선물을 받았습니다."
  ],
  "新手礼包只能选择皮蛋或黑妞，以及蓝、绿、青绿、紫色。": [
    "The starter pack offers Dao or Diz, with blue, green, teal or purple paint.",
    "초보자 선물은 다오 또는 디지니와 파랑, 초록, 청록, 보라 색상 중에서 선택할 수 있습니다."
  ],
  "该账号已在其他地方在线，请先退出另一处登录。": [
    "This account is signed in elsewhere. Sign out there first.",
    "다른 곳에서 접속 중인 계정입니다. 먼저 다른 접속을 종료하세요."
  ],
  "请求编号与之前的请求冲突，请重试。": [
    "The request ID conflicts with an earlier request. Please try again.",
    "요청 번호가 이전 요청과 충돌합니다. 다시 시도하세요."
  ],
  "账号已被封禁。": [
    "This account is banned.",
    "이 계정은 이용이 정지되었습니다."
  ],
  "（原因：{value}）": [
    " (Reason: {value})",
    " (사유: {value})"
  ],
  "账号已被封禁{value}": [
    "This account is banned{value}",
    "이 계정은 이용이 정지되었습니다{value}"
  ],
  "账号已被永久封禁{value}": [
    "This account is permanently banned{value}",
    "이 계정은 영구 이용 정지되었습니다{value}"
  ],
  "账号已被封禁，解封时间：{value}{value2}": [
    "This account is banned until {value} (UTC+8){value2}",
    "이 계정은 {value} (UTC+8)까지 이용이 정지됩니다{value2}"
  ],
  "昵称已被使用，请换一个昵称。": [
    "This nickname is taken. Please choose another.",
    "이미 사용 중인 닉네임입니다. 다른 닉네임을 선택하세요."
  ],
  "昵称格式不正确，请重新输入。": [
    "Invalid nickname format. Please enter it again.",
    "닉네임 형식이 올바르지 않습니다. 다시 입력하세요."
  ],
  "比赛正在准备或进行中，无法修改房间。": [
    "The race is preparing or in progress. Room settings cannot be changed.",
    "경기 준비 중이거나 진행 중에는 방 설정을 변경할 수 없습니다."
  ],
  "至少需要两名玩家。": [
    "At least two players are required.",
    "플레이어가 최소 2명 필요합니다."
  ],
  "请房主先选择赛道。": [
    "The host must choose a track first.",
    "방장이 먼저 트랙을 선택해야 합니다."
  ],
  "有玩家的装备尚未同步。": [
    "Some players' equipment has not synced yet.",
    "일부 플레이어의 장비가 아직 동기화되지 않았습니다."
  ],
  "请等待其他玩家准备，并关闭我的物品。": [
    "Wait for other players to get ready and close My Items.",
    "다른 플레이어가 준비할 때까지 기다리고 내 아이템 창을 닫으세요."
  ],
  "红蓝两队都需要有玩家。": [
    "Both red and blue teams need players.",
    "레드팀과 블루팀에 모두 플레이어가 있어야 합니다."
  ],
  "有玩家尚未接入多人驾驶功能。": [
    "Some players do not support multiplayer driving yet.",
    "일부 플레이어가 멀티플레이 주행을 아직 지원하지 않습니다."
  ],
  "该局比赛已经结束或取消。": [
    "This race has ended or been cancelled.",
    "이 경기는 종료되었거나 취소되었습니다."
  ],
  "有玩家加载超时，本次开赛已取消，请重新准备。": [
    "A player timed out while loading. The start was cancelled. Please get ready again.",
    "플레이어의 로딩 시간이 초과되어 시작이 취소되었습니다. 다시 준비하세요."
  ],
  "有玩家加载失败，本次开赛已取消。": [
    "A player failed to load. The race start was cancelled.",
    "플레이어가 로딩에 실패하여 경기 시작이 취소되었습니다."
  ],
  "有玩家在开赛前离开，本次开赛已取消。": [
    "A player left before the race. The start was cancelled.",
    "시작 전에 플레이어가 나가서 경기 시작이 취소되었습니다."
  ],
  "房主已取消本次开赛。": [
    "The host cancelled the race start.",
    "방장이 경기 시작을 취소했습니다."
  ],
  "房间密码错误，请重新输入。": [
    "Incorrect room password. Please enter it again.",
    "방 비밀번호가 올바르지 않습니다. 다시 입력하세요."
  ],
  "房间已满，请选择其他房间。": [
    "This room is full. Please choose another.",
    "방이 가득 찼습니다. 다른 방을 선택하세요."
  ],
  "房间已经关闭，请刷新列表。": [
    "This room has closed. Please refresh the list.",
    "방이 닫혔습니다. 목록을 새로고침하세요."
  ],
  "该队伍人数已满，请选择另一队。": [
    "This team is full. Please choose the other team.",
    "팀이 가득 찼습니다. 다른 팀을 선택하세요."
  ],
  "房间刚刚发生变化，已刷新，请再操作一次。": [
    "The room changed and has been refreshed. Please try again.",
    "방 정보가 변경되어 새로고침했습니다. 다시 시도하세요."
  ],
  "只有房主可以执行此操作。": [
    "Only the host can do this.",
    "방장만 이 작업을 할 수 있습니다."
  ],
  "该玩家已经离开房间。": [
    "This player has left the room.",
    "해당 플레이어가 방을 나갔습니다."
  ],
  "游戏资源版本不同，无法加入该房间。": [
    "Your game resource version does not match this room.",
    "게임 리소스 버전이 달라 이 방에 입장할 수 없습니다."
  ],
  "房间数量已达上限，请稍后再试。": [
    "The room limit has been reached. Please try again later.",
    "방 개수가 한도에 도달했습니다. 잠시 후 다시 시도하세요."
  ],
  "你已经不在该房间中。": [
    "You are no longer in this room.",
    "이미 이 방에서 나갔습니다."
  ],
  "你已经加入一个房间，请先退出。": [
    "You are already in a room. Please leave it first.",
    "이미 다른 방에 입장해 있습니다. 먼저 나가세요."
  ],
  "该席位不在本房间的人数范围内。": [
    "This seat is outside the room's capacity.",
    "이 자리는 방의 정원 범위를 벗어납니다."
  ],
  "该席位已有玩家，不能关闭。": [
    "This seat is occupied and cannot be closed.",
    "플레이어가 있는 자리는 닫을 수 없습니다."
  ],
  "已有移出投票正在进行。": [
    "A kick vote is already in progress.",
    "이미 강퇴 투표가 진행 중입니다."
  ],
  "这次投票已经结束。": [
    "This vote has ended.",
    "이 투표는 종료되었습니다."
  ],
  "你不能参与这次投票，或已经投过票。": [
    "You cannot vote here or have already voted.",
    "이 투표에 참여할 수 없거나 이미 투표했습니다."
  ],
  "请先关闭我的物品，再准备。": [
    "Close My Items before getting ready.",
    "준비하기 전에 내 아이템 창을 닫으세요."
  ],
  "房主通过开始按钮发起比赛，无需准备。": [
    "The host starts the race with Start and does not need to get ready.",
    "방장은 준비 없이 시작 버튼으로 경기를 시작합니다."
  ],
  "请先取消准备，再更换队伍或道具。": [
    "Cancel Ready before changing teams or items.",
    "팀이나 아이템을 변경하려면 먼저 준비를 취소하세요."
  ],
  "房间倒数已进入最后三秒，不能取消准备。": [
    "The countdown has reached the final three seconds. Ready cannot be cancelled.",
    "카운트다운이 마지막 3초에 진입하여 준비를 취소할 수 없습니다."
  ],
  "发送过快，请稍后重试。": [
    "You are sending too quickly. Please try again shortly.",
    "너무 빠르게 전송하고 있습니다. 잠시 후 다시 시도하세요."
  ],
  "联机前端与后端版本不一致，请同步更新。": [
    "Client and server versions do not match. Please update both.",
    "클라이언트와 서버 버전이 일치하지 않습니다. 같은 버전으로 업데이트하세요."
  ],
  "房间正在比赛中，请等本局结束后再加入。": [
    "A race is in progress. Please join after it ends.",
    "경기가 진행 중입니다. 종료 후 입장하세요."
  ],
  "暂无可用的比赛服务器，本次开赛已取消，请稍后再试。": [
    "No race server is available. The start was cancelled. Please try again later.",
    "이용 가능한 경기 서버가 없어 시작이 취소되었습니다. 잠시 후 다시 시도하세요."
  ],
  "比赛服务器没有响应，本次开赛已取消，请重新开始。": [
    "The race server did not respond. Please start the race again.",
    "경기 서버가 응답하지 않아 시작이 취소되었습니다. 다시 시작하세요."
  ],
  "比赛服务器已断开，本局比赛已结束，房间已恢复。": [
    "The race server disconnected. The race has ended and the room is ready again.",
    "경기 서버 연결이 끊겼습니다. 경기가 종료되고 방이 복구되었습니다."
  ],
  "你不在这局比赛的名单中。": [
    "You are not on this race's player list.",
    "이 경기의 참가자 명단에 없습니다."
  ],
  "该昵称已被使用或已在游戏中。": [
    "This nickname is taken or already in use in the game.",
    "이미 사용 중이거나 게임에 접속 중인 닉네임입니다."
  ],
  "登录已失效，请重新登录后再进入多人游戏。": [
    "Your session expired. Sign in again to enter multiplayer.",
    "로그인이 만료되었습니다. 다시 로그인한 후 멀티플레이에 입장하세요."
  ],
  "游戏服务器需要入场票据，请重新进入多人游戏。": [
    "An entry ticket is required. Please enter multiplayer again.",
    "게임 서버 입장권이 필요합니다. 멀티플레이에 다시 입장하세요."
  ],
  "入场票据无效，请重新进入多人游戏。": [
    "Invalid entry ticket. Please enter multiplayer again.",
    "입장권이 유효하지 않습니다. 멀티플레이에 다시 입장하세요."
  ],
  "入场票据已过期，请重新进入多人游戏。": [
    "Your entry ticket expired. Please enter multiplayer again.",
    "입장권이 만료되었습니다. 멀티플레이에 다시 입장하세요."
  ],
  "入场票据已被使用，请重新进入多人游戏。": [
    "Your entry ticket has already been used. Please enter multiplayer again.",
    "이미 사용한 입장권입니다. 멀티플레이에 다시 입장하세요."
  ],
  "入场票据不属于该游戏服务器，请重新选择服务器。": [
    "Your entry ticket is for another server. Please choose a server again.",
    "다른 서버의 입장권입니다. 서버를 다시 선택하세요."
  ],
  "游戏服务器与数据服务不匹配，请联系服务器管理员。": [
    "The game and data servers do not match. Please contact the server administrator.",
    "게임 서버와 데이터 서비스가 일치하지 않습니다. 서버 관리자에게 문의하세요."
  ],
  "所选游戏服务器已下线，请重新选择服务器。": [
    "The selected server is offline. Please choose another.",
    "선택한 게임 서버가 오프라인입니다. 다른 서버를 선택하세요."
  ],
  "所选游戏服务器已满，请选择其他服务器。": [
    "The selected server is full. Please choose another.",
    "선택한 게임 서버가 가득 찼습니다. 다른 서버를 선택하세요."
  ],
  "游戏服务器人数已满，请稍后再试或选择其他服务器。": [
    "The server is full. Try again later or choose another server.",
    "게임 서버가 가득 찼습니다. 잠시 후 다시 시도하거나 다른 서버를 선택하세요."
  ],
  "游戏服务器繁忙，请稍后再试或选择其他服务器。": [
    "The server is busy. Try again later or choose another server.",
    "게임 서버가 혼잡합니다. 잠시 후 다시 시도하거나 다른 서버를 선택하세요."
  ],
  "游戏服务器正在关闭，请重新进入多人游戏并选择其他服务器。": [
    "The server is shutting down. Re-enter multiplayer and choose another server.",
    "게임 서버가 종료 중입니다. 멀티플레이에 다시 입장하여 다른 서버를 선택하세요."
  ],
  "该游戏服务器的房间数量已达上限，请加入已有房间或选择其他服务器。": [
    "This server has reached its room limit. Join an existing room or choose another server.",
    "서버의 방 개수가 한도에 도달했습니다. 기존 방에 입장하거나 다른 서버를 선택하세요."
  ],
  "请先完成新车手注册，领取新手礼包后再进入多人游戏。": [
    "Complete new racer registration and claim your starter pack before entering multiplayer.",
    "신규 라이더 등록을 완료하고 초보자 선물을 받은 후 멀티플레이에 입장하세요."
  ],
  "装备中有未拥有或已过期的物品，请在「选择赛车」或车库中更换后再试。": [
    "Some equipped items are unowned or expired. Change them in Choose Kart or the garage and try again.",
    "보유하지 않았거나 만료된 장비가 있습니다. 카트 선택 또는 차고에서 교체 후 다시 시도하세요."
  ],
  "游戏服务器版本与前端不一致，请选择其他服务器或联系服务器管理员。": [
    "The server version does not match the client. Choose another server or contact the administrator.",
    "게임 서버와 클라이언트 버전이 일치하지 않습니다. 다른 서버를 선택하거나 관리자에게 문의하세요."
  ],
  "无法连接所选游戏服务器（可能已下线、已满、繁忙、正在关闭或不信任本网页），请稍后再试或选择其他服务器。": [
    "Cannot connect to this server. It may be offline, full, busy, shutting down, or blocking this website. Try later or choose another server.",
    "선택한 서버에 연결할 수 없습니다. 오프라인, 정원 초과, 혼잡, 종료 중이거나 이 웹사이트를 허용하지 않을 수 있습니다. 잠시 후 다시 시도하거나 다른 서버를 선택하세요."
  ],
  "连接游戏服务器超时，请稍后再试或选择其他服务器。": [
    "The server connection timed out. Try again later or choose another server.",
    "게임 서버 연결 시간이 초과되었습니다. 잠시 후 다시 시도하거나 다른 서버를 선택하세요."
  ],
  "挡人模式至少需要五名玩家。": [
    "Blocker mode requires at least five players.",
    "블로커 모드는 플레이어가 최소 5명 필요합니다."
  ],
  "该赛道未开放当前玩法。": [
    "This track does not support the selected mode.",
    "이 트랙은 선택한 모드를 지원하지 않습니다."
  ],
  "只有本局跑者可以上报到达终点。": [
    "Only this race's runner can report reaching the finish.",
    "이 경기의 주자만 결승선 도착을 보고할 수 있습니다."
  ],
  "在线 {value}/{value2} · 房间 {value3}": [
    "Online {value}/{value2} · Rooms {value3}",
    "접속 {value}/{value2} · 방 {value3}"
  ],
  "选择游戏服务器": [
    "Choose game server",
    "게임 서버 선택"
  ],
  "想一起玩的玩家请选择同一个服务器。": [
    "Choose the same server to play together.",
    "함께 플레이하려면 같은 서버를 선택하세요."
  ],
  "游戏服务器": [
    "Game server",
    "게임 서버"
  ],
  "进入服务器": [
    "Enter server",
    "서버 입장"
  ],
  "请选择一个游戏服务器。": [
    "Please choose a game server.",
    "게임 서버를 선택하세요."
  ],
  "昵称须为 1–18 字，且不能包含控制字符或尖括号。": [
    "Nicknames must be 1–18 characters with no control characters or angle brackets.",
    "닉네임은 1–18자여야 하며 제어 문자나 꺾쇠괄호를 포함할 수 없습니다."
  ],
  "昵称检查失败。": [
    "Could not check nickname availability.",
    "닉네임 사용 가능 여부를 확인하지 못했습니다."
  ],
  "游客昵称": [
    "Guest nickname",
    "게스트 닉네임"
  ],
  "这个昵称已被使用，请换一个昵称。": [
    "This nickname is already taken. Please choose another.",
    "이미 사용 중인 닉네임입니다. 다른 닉네임을 선택하세요."
  ],
  "请输入进入多人游戏时使用的昵称。": [
    "Enter a nickname to use in multiplayer.",
    "멀티플레이에서 사용할 닉네임을 입력하세요."
  ],
  "1–18 字昵称": [
    "Nickname (1–18 characters)",
    "닉네임 (1–18자)"
  ],
  "进入多人游戏": [
    "Enter multiplayer",
    "멀티플레이 입장"
  ],
  "昵称已被注册或当前有人使用，请换一个。": [
    "This nickname is registered or currently in use. Please choose another.",
    "등록되었거나 현재 사용 중인 닉네임입니다. 다른 닉네임을 선택하세요."
  ],
  "普通竞速": [
    "Standard Speed Race",
    "일반 스피드전"
  ],
  "LTE Web试玩": [
    "LTE Web Trial",
    "LTE 웹 체험"
  ],
  "未知的房间玩法。": [
    "Unknown room mode.",
    "알 수 없는 방 모드입니다."
  ],
  "道具赛暂时仅开放 P3553 资源版本。": [
    "Item races currently require P3553 resources.",
    "아이템전은 현재 P3553 리소스 버전에서만 지원됩니다."
  ],
  "娱乐模式暂时仅开放 P3553 资源版本。": [
    "Arcade modes currently require P3553 resources.",
    "아케이드 모드는 현재 P3553 리소스 버전에서만 지원됩니다."
  ],
  "LTE Web试玩：三张专用地图全部随机，Z/X左右躲闪；自动补氮气与香蕉事件尚未实现。": [
    "LTE Web Trial: three random tracks; Z/X to dodge left/right. Automatic boost and banana events are not available yet.",
    "LTE 웹 체험: 전용 트랙 3개 무작위 선택, Z/X로 좌우 회피. 자동 부스터 충전과 바나나 이벤트는 아직 지원되지 않습니다."
  ],
  "找到 {value} 个房间，点击房间即可加入。": [
    "Found {value} rooms. Select a room to join.",
    "방 {value}개를 찾았습니다. 방을 선택하여 입장하세요."
  ],
  "{value}大厅暂无房间，可以创建房间邀请其他玩家加入。": [
    "No rooms in the {value} lobby. Create a room and invite other players.",
    "{value} 로비에 방이 없습니다. 방을 만들고 다른 플레이어를 초대하세요."
  ],
  "你的装备中有已过期或未拥有的物品，已换回默认装备。请在「选择赛车」中确认装备后再准备。": [
    "Unowned or expired items were replaced with default equipment. Check Choose Kart before getting ready.",
    "보유하지 않았거나 만료된 아이템을 기본 장비로 교체했습니다. 카트 선택에서 장비를 확인한 후 준비하세요."
  ],
  "有玩家的装备中有已过期或未拥有的物品，已取消其准备。请等待更换装备后再开始比赛。": [
    "A player has unowned or expired equipment and is no longer ready. Wait for them to change it before starting.",
    "보유하지 않았거나 만료된 장비가 있는 플레이어의 준비를 취소했습니다. 장비 교체 후 경기를 시작하세요."
  ],
  "无法开始比赛": [
    "Cannot start race",
    "경기를 시작할 수 없습니다"
  ],
  "无法准备": [
    "Cannot get ready",
    "준비할 수 없습니다"
  ],
  "本页没有可快速加入的公开房间，请翻页或创建房间。": [
    "No open public room is available on this page. Change pages or create a room.",
    "이 페이지에 빠른 입장이 가능한 공개 방이 없습니다. 페이지를 넘기거나 방을 만드세요."
  ],
  "房间设置已更新。": [
    "Room settings updated.",
    "방 설정이 변경되었습니다."
  ],
  "输入房间密码": [
    "Enter room password",
    "방 비밀번호 입력"
  ],
  "房间密码": [
    "Room password",
    "방 비밀번호"
  ],
  "加入房间": [
    "Join room",
    "방 입장"
  ],
  "选择队伍": [
    "Choose team",
    "팀 선택"
  ],
  "红队": [
    "Red team",
    "레드팀"
  ],
  "蓝队": [
    "Blue team",
    "블루팀"
  ],
  "确定要离开队友退出房间吗": [
    "Leave your teammates and exit the room?",
    "팀원을 두고 방을 나가시겠습니까?"
  ],
  "踢人投票": [
    "Kick vote",
    "강퇴 투표"
  ],
  "是否同意将 {value} 移出房间？": [
    "Remove {value} from the room?",
    "{value} 님을 방에서 강퇴하는 데 동의하십니까?"
  ],
  "反对": [
    "Vote no",
    "반대"
  ],
  "你已被移出房间。": [
    "You have been removed from the room.",
    "방에서 강퇴되었습니다."
  ],
  "房间连续 10 分钟只有你一人，已自动解散。": [
    "The room closed automatically after you were alone for 10 minutes.",
    "10분 동안 혼자 있어 방이 자동으로 닫혔습니다."
  ],
  "未知的房间玩法": [
    "Unknown room mode",
    "알 수 없는 방 모드"
  ],
  "房间正在比赛中，本局结束后即可准备。": [
    "A race is in progress. You can get ready after it ends.",
    "경기가 진행 중입니다. 이번 경기가 끝나면 준비할 수 있습니다."
  ],
  "你未能完成加载，已退出本局比赛；其他玩家继续比赛，本局结束后即可准备。": [
    "You did not finish loading and left this race. Others will continue; you can get ready after it ends.",
    "로딩을 완료하지 못하여 이번 경기에서 나갔습니다. 다른 플레이어는 계속 경기하며, 경기 종료 후 준비할 수 있습니다."
  ],
  "已返回原房间，等待其他玩家结束结算；全部返回后可重新准备。": [
    "Back in the room. Wait for all players to finish viewing results before getting ready again.",
    "원래 방으로 돌아왔습니다. 모든 플레이어가 결과 확인을 마치고 돌아오면 다시 준비할 수 있습니다."
  ],
  "正在加载比赛，{value}/{value2} 人已就绪…": [
    "Loading race, {value}/{value2} players ready…",
    "경기 로딩 중, {value}/{value2}명 준비 완료…"
  ],
  "已加载玩家等待统一起跑；超时玩家已按掉线处理。": [
    "Loaded players are waiting for the start. Players who timed out were disconnected.",
    "로딩을 마친 플레이어는 동시 출발을 기다립니다. 시간 초과 플레이어는 연결 종료 처리되었습니다."
  ],
  "选择赛车：{value}": [
    "Choose kart: {value}",
    "카트 선택: {value}"
  ],
  "联机服务已断开。请返回单人游戏，再重新进入多人游戏。": [
    "Online service disconnected. Return to single player, then enter multiplayer again.",
    "온라인 서비스 연결이 끊겼습니다. 싱글 플레이로 돌아간 후 멀티플레이에 다시 입장하세요."
  ],
  "自动准备已{value}。": [
    "Auto Ready {value}.",
    "자동 준비 {value}."
  ],
  "开启": [
    "enabled",
    "켜짐"
  ],
  "无法进入游戏服务器：{value}": [
    "Cannot enter game server: {value}",
    "게임 서버에 입장할 수 없습니다: {value}"
  ],
  "无法验证联机服务版本，请检查后端服务。": [
    "Cannot verify the online service version. Please check the server.",
    "온라인 서비스 버전을 확인할 수 없습니다. 서버를 확인하세요."
  ],
  "联机前端版本 {value}，后端版本 {value2}。请同步更新后端。": [
    "Client version {value}; server version {value2}. Please update the server to match.",
    "클라이언트 버전 {value}, 서버 버전 {value2}. 서버를 같은 버전으로 업데이트하세요."
  ],
  "无法打开多人登录：{value}": [
    "Cannot open multiplayer login: {value}",
    "멀티플레이 로그인을 열 수 없습니다: {value}"
  ],
  "无法打开多人游戏：{value}": [
    "Cannot open multiplayer: {value}",
    "멀티플레이를 열 수 없습니다: {value}"
  ],
  "多人大厅已打开，正在连接房间服务…": [
    "Multiplayer lobby open. Connecting to room services…",
    "멀티플레이 로비가 열렸습니다. 방 서비스 연결 중…"
  ],
  "多人游戏：{value}": [
    "Multiplayer: {value}",
    "멀티플레이: {value}"
  ],
  "多人游戏：未进入游戏服务器。请返回单人游戏，再重新进入多人游戏。": [
    "Multiplayer: no game server joined. Return to single player, then enter multiplayer again.",
    "멀티플레이: 게임 서버에 입장하지 않았습니다. 싱글 플레이로 돌아간 후 다시 입장하세요."
  ],
  "房间服务身份未确认": [
    "Room service identity not confirmed",
    "방 서비스 인증이 확인되지 않았습니다"
  ],
  "节点 {value}": [
    "Node {value}",
    "노드 {value}"
  ],
  "请选择比赛频道。": [
    "Please choose a race channel.",
    "경기 채널을 선택하세요."
  ],
  "{value}的房间": [
    "{value}'s room",
    "{value}의 방"
  ],
  "缺少普通建房模板": [
    "Room creation template is missing",
    "방 만들기 템플릿이 없습니다"
  ],
  "缺少选择游戏下拉控件": [
    "Game selection dropdown is missing",
    "게임 선택 드롭다운이 없습니다"
  ],
  "缺少人数下拉模板": [
    "Player count dropdown template is missing",
    "인원 선택 드롭다운 템플릿이 없습니다"
  ],
  "选择游戏": [
    "Choose game",
    "게임 선택"
  ],
  "组队竞速": [
    "Team Speed",
    "팀 스피드"
  ],
  "个人竞速": [
    "Solo Speed",
    "개인 스피드"
  ],
  "设置房间密码": [
    "Set room password",
    "방 비밀번호 설정"
  ],
  "确定建房": [
    "Create room",
    "방 만들기"
  ],
  "挡人模式（Web）": [
    "Blocker Mode (Web)",
    "블로커 모드 (웹)"
  ],
  "个人LTE Web试玩": [
    "Solo LTE Web Trial",
    "개인 LTE 웹 체험"
  ],
  "组队LTE Web试玩": [
    "Team LTE Web Trial",
    "팀 LTE 웹 체험"
  ],
  "个人幽灵标准": [
    "Solo Ghost Standard",
    "개인 고스트 일반"
  ],
  "组队幽灵标准": [
    "Team Ghost Standard",
    "팀 고스트 일반"
  ],
  "个人幽灵无限加速": [
    "Solo Ghost Unlimited Boost",
    "개인 고스트 무한 부스터"
  ],
  "组队幽灵无限加速": [
    "Team Ghost Unlimited Boost",
    "팀 고스트 무한 부스터"
  ],
  "个人{value}": [
    "Solo {value}",
    "개인 {value}"
  ],
  "组队{value}": [
    "Team {value}",
    "팀 {value}"
  ],
  "无效的普通竞速类别": [
    "Invalid speed race category",
    "유효하지 않은 스피드전 분류입니다"
  ],
  "缺少普通建房的下拉选项模板": [
    "Room creation dropdown options are missing",
    "방 만들기 드롭다운 옵션 템플릿이 없습니다"
  ],
  "缺少普通房间设置模板": [
    "Room settings template is missing",
    "방 설정 템플릿이 없습니다"
  ],
  "房间设置": [
    "Room settings",
    "방 설정"
  ],
  "表情": [
    "Emotes",
    "이모티콘"
  ],
  "关闭席位 {value}": [
    "Close seat {value}",
    "{value}번 자리 닫기"
  ],
  "开启席位 {value}": [
    "Open seat {value}",
    "{value}번 자리 열기"
  ],
  "移出 {value}": [
    "Remove {value}",
    "{value} 강퇴"
  ],
  "将房主移交给 {value}": [
    "Make {value} the host",
    "{value}에게 방장 넘기기"
  ],
  "空席位信息": [
    "Empty seat info",
    "빈 자리 정보"
  ],
  "无限加速": [
    "Unlimited Boost",
    "무한 부스터"
  ],
  "组队竞速赛": [
    "Team Speed Race",
    "팀 스피드전"
  ],
  "个人竞速赛": [
    "Solo Speed Race",
    "개인 스피드전"
  ],
  "赛": [
    "Race",
    "레이스"
  ],
  "{team}{mode}{speed}": [
    "{team} {mode} {speed}",
    "{team} {mode} {speed}"
  ],
  "正在处理…": [
    "Processing…",
    "처리 중…"
  ],
  "比赛结算中，请稍候": [
    "Processing race results, please wait",
    "경기 결과 처리 중입니다. 잠시 기다리세요"
  ],
  "比赛进行中，请稍候": [
    "Race in progress, please wait",
    "경기 진행 중입니다. 잠시 기다리세요"
  ],
  "自动开始倒数 {value}": [
    "Auto start in {value}",
    "자동 시작까지 {value}"
  ],
  "移出投票 {value}/{value2}": [
    "Kick vote {value}/{value2}",
    "강퇴 투표 {value}/{value2}"
  ],
  "等待中": [
    "Waiting",
    "대기 중"
  ],
  "连接已断开": [
    "Disconnected",
    "연결 끊김"
  ],
  "限制时间：{value} 分钟": [
    "Time limit: {value} minutes",
    "제한 시간: {value}분"
  ],
  "房间聊天，按回车激活；再按发送，空内容取消选中": [
    "Room chat: press Enter to type, then again to send; send an empty message to unfocus",
    "방 채팅: Enter로 입력하고 다시 Enter로 전송합니다. 빈 메시지는 입력을 종료합니다"
  ],
  "准备": [
    "Ready",
    "준비"
  ],
  "取消准备": [
    "Cancel Ready",
    "준비 취소"
  ],
  "开始比赛（尚未接入）": [
    "Start race (not available yet)",
    "경기 시작 (아직 지원되지 않음)"
  ],
  "选择赛车": [
    "Choose kart",
    "카트 선택"
  ],
  "全部随机（挡人模式限定24张）": [
    "Random (24 Blocker tracks)",
    "전체 랜덤 (블로커 전용 24개 트랙)"
  ],
  "全部随机（LTE模式限定3张）": [
    "Random (3 LTE tracks)",
    "전체 랜덤 (LTE 전용 3개 트랙)"
  ],
  "由房主选择赛道": [
    "The host chooses the track",
    "방장이 트랙을 선택합니다"
  ],
  "队伍随机分配 {value}": [
    "Random teams {value}",
    "팀 무작위 배정 {value}"
  ],
  "正在加载赛道…": [
    "Loading track…",
    "트랙 로딩 중…"
  ],
  "尚未选择赛道": [
    "No track selected",
    "트랙이 선택되지 않았습니다"
  ],
  "全部随机（LTE限定3张）": [
    "Random (3 LTE tracks)",
    "전체 랜덤 (LTE 전용 3개 트랙)"
  ],
  "本地资源中没有房主选择的赛道": [
    "The host's track is not available in local resources",
    "방장이 선택한 트랙이 로컬 리소스에 없습니다"
  ],
  "赛道资源缺失": [
    "Track resources are missing",
    "트랙 리소스가 없습니다"
  ],
  "赛道卡片资源缺失或不唯一": [
    "Track card resource is missing or ambiguous",
    "트랙 카드 리소스가 없거나 중복됩니다"
  ],
  "赛道主题或难度资源缺失": [
    "Track theme or difficulty resource is missing",
    "트랙 테마 또는 난이도 리소스가 없습니다"
  ],
  "发起移出投票": [
    "Start kick vote",
    "강퇴 투표 시작"
  ],
  "对 {value} 发起移出投票？": [
    "Start a vote to remove {value}?",
    "{value} 님에 대한 강퇴 투표를 시작하시겠습니까?"
  ],
  "移交房主": [
    "Transfer host",
    "방장 넘기기"
  ],
  "将房主移交给 {value}？": [
    "Make {value} the host?",
    "{value} 님에게 방장을 넘기시겠습니까?"
  ],
  "已进入房间。支持个人和组队竞速，可使用本地车库改装。": [
    "Joined the room. Solo and team speed races are available. Customize your kart in the local garage.",
    "방에 입장했습니다. 개인전과 팀 스피드전을 지원하며 로컬 차고에서 카트를 튜닝할 수 있습니다."
  ],
  "已进入房间。可选车、选图、聊天、准备和管理成员；比赛尚未接入。": [
    "Joined the room. Kart and track selection, chat, ready and player management are available; racing is not ready yet.",
    "방에 입장했습니다. 카트와 트랙 선택, 채팅, 준비, 멤버 관리를 사용할 수 있습니다. 경기는 아직 지원되지 않습니다."
  ],
  "房间界面加载失败：{value}。已断开房间，请返回单人游戏重试。": [
    "Room UI failed to load: {value}. Disconnected from the room. Return to single player and try again.",
    "방 화면 로딩 실패: {value}. 방 연결을 종료했습니다. 싱글 플레이로 돌아간 후 다시 시도하세요."
  ],
  "房间设置响应不一致。": [
    "The room settings response did not match.",
    "방 설정 응답이 일치하지 않습니다."
  ],
  "请先选择比赛频道。": [
    "Choose a race channel first.",
    "먼저 경기 채널을 선택하세요."
  ],
  "选择赛道：{value}": [
    "Choose track: {value}",
    "트랙 선택: {value}"
  ],
  "已加载 {value}/{value2} 人，等待统一起跑": [
    "{value}/{value2} players loaded, waiting for the start",
    "{value}/{value2}명 로딩 완료, 동시 출발 대기 중"
  ],
  "本局连接缺少聊天通道。": [
    "Chat is unavailable on this race connection.",
    "이번 경기 연결에 채팅 채널이 없습니다."
  ],
  "比赛聊天": [
    "Race chat",
    "경기 채팅"
  ],
  "聊天频道": [
    "Chat channel",
    "채팅 채널"
  ],
  "{value}聊天内容": [
    "{value} chat message",
    "{value} 채팅 내용"
  ],
  "当前阶段不能发送文字消息。": [
    "Text messages cannot be sent right now.",
    "현재 단계에서는 문자 메시지를 보낼 수 없습니다."
  ],
  "{value}聊天发送失败：{value2}": [
    "{value} chat failed: {value2}",
    "{value} 채팅 전송 실패: {value2}"
  ],
  "比赛": [
    "Race",
    "경기"
  ],
  "比赛服务器身份未确认": [
    "Race server identity not confirmed",
    "경기 서버 인증이 확인되지 않았습니다"
  ],
  "正在连接比赛服务器「{value}」…": [
    "Connecting to race server “{value}”…",
    "경기 서버 「{value}」 연결 중…"
  ],
  "比赛服务器：{value}": [
    "Race server: {value}",
    "경기 서버: {value}"
  ],
  "无法连接比赛服务器「{value}」：{value2}。": [
    "Cannot connect to race server “{value}”: {value2}.",
    "경기 서버 「{value}」에 연결할 수 없습니다: {value2}."
  ],
  "本局无法参加，其他玩家比赛结束后房间会恢复。": [
    "You cannot join this race. The room will return after the other players finish.",
    "이번 경기에 참가할 수 없습니다. 다른 플레이어의 경기가 끝나면 방이 복구됩니다."
  ],
  "与比赛服务器的连接已断开，已退出本局比赛并回到多人大厅。": [
    "Race server disconnected. You have left the race and returned to the multiplayer lobby.",
    "경기 서버 연결이 끊겼습니다. 경기에서 나가 멀티플레이 로비로 돌아왔습니다."
  ],
  "正在分配卡丁城服务器…": [
    "Assigning a Kart City server…",
    "카트 시티 서버 배정 중…"
  ],
  "与卡丁城服务器的连接已断开。": [
    "Disconnected from the Kart City server.",
    "카트 시티 서버 연결이 끊겼습니다."
  ],
  "正在连接卡丁城服务器「{value}」…": [
    "Connecting to Kart City server “{value}”…",
    "카트 시티 서버 「{value}」 연결 중…"
  ],
  "进入卡丁城失败：{value}": [
    "Could not enter Kart City: {value}",
    "카트 시티 입장 실패: {value}"
  ],
  "比赛加载中": [
    "Loading race",
    "경기 로딩 중"
  ],
  "无法创建多人加载画面。": [
    "Cannot create the multiplayer loading screen.",
    "멀티플레이 로딩 화면을 만들 수 없습니다."
  ],
  "游戏即将开始，稍等一下哦~。  {value}/{value2}": [
    "The race is about to start. Please wait!  {value}/{value2}",
    "곧 경기가 시작됩니다. 잠시만 기다려 주세요!  {value}/{value2}"
  ],
  "本局奖励 {value}": [
    "Race rewards {value}",
    "이번 경기 보상 {value}"
  ],
  "本局结果展示资源未就绪。": [
    "Race results resources are not ready.",
    "경기 결과 표시 리소스가 준비되지 않았습니다."
  ],
  "挡人专属结算场景未就绪。": [
    "The Blocker results scene is not ready.",
    "블로커 전용 결과 장면이 준비되지 않았습니다."
  ],
  "本局颁奖资源未就绪。": [
    "Race podium resources are not ready.",
    "이번 경기 시상 리소스가 준비되지 않았습니다."
  ],
  "多人比赛已释放。": [
    "This multiplayer race has been disposed.",
    "이 멀티플레이 경기가 해제되었습니다."
  ],
  "本机加载完成，等待其他玩家和统一起跑通知。": [
    "Loading complete. Waiting for other players and the start signal.",
    "로딩 완료. 다른 플레이어와 동시 출발 신호를 기다리는 중입니다."
  ],
  "LTE Web试玩：Z左躲闪、X右躲闪；自动补氮气及香蕉事件尚未接齐。": [
    "LTE Web Trial: Z to dodge left, X to dodge right. Automatic boost and banana events are not ready yet.",
    "LTE 웹 체험: Z로 왼쪽 회피, X로 오른쪽 회피. 자동 부스터 충전과 바나나 이벤트는 아직 지원되지 않습니다."
  ],
  "沿用设置中的驾驶按键，等待统一起跑。": [
    "Use your configured driving keys. Waiting for the start signal.",
    "설정된 주행 키를 사용합니다. 동시 출발 신호를 기다리세요."
  ],
  "退出失败：{value}": [
    "Could not leave: {value}",
    "나가기 실패: {value}"
  ],
  "多人比赛已停止": [
    "Multiplayer race stopped",
    "멀티플레이 경기가 중지되었습니다"
  ],
  "多人比赛已停止：{value}": [
    "Multiplayer race stopped: {value}",
    "멀티플레이 경기 중지: {value}"
  ],
  "成绩展示结束后自动返回原房间。": [
    "You will return to the original room after the results.",
    "결과 표시가 끝나면 원래 방으로 자동으로 돌아갑니다."
  ],
  "挡人任务横幅缺少本局身份。": [
    "Blocker mission banner is missing your race role.",
    "블로커 임무 배너에 이번 경기 역할이 없습니다."
  ],
  "挡人开赛缺少原版任务横幅。": [
    "The original Blocker mission banner is missing.",
    "블로커 시작 임무 배너가 없습니다."
  ],
  "挡人开赛缺少原版任务横幅尺寸。": [
    "Blocker mission banner dimensions are missing.",
    "블로커 시작 임무 배너 크기 정보가 없습니다."
  ],
  "红方任务": [
    "Red team mission",
    "레드팀 임무"
  ],
  "蓝方任务": [
    "Blue team mission",
    "블루팀 임무"
  ],
  "本局任务横幅已取消。": [
    "The race mission banner was cancelled.",
    "이번 경기 임무 배너가 취소되었습니다."
  ],
  "本局任务横幅不能重复开始。": [
    "The race mission banner cannot start twice.",
    "이번 경기 임무 배너를 중복 시작할 수 없습니다."
  ],
  "本局任务横幅已释放。": [
    "The race mission banner has been disposed.",
    "이번 경기 임무 배너가 해제되었습니다."
  ],
  "RP 结果窗口缺少本局抽取身份。": [
    "The RP result window is missing this race's draw identity.",
    "RP 결과 창에 이번 경기 추첨 정보가 없습니다."
  ],
  "RP 抽取物品缺少精确资源身份。": [
    "A drawn RP item is missing its resource identity.",
    "RP 추첨 아이템의 정확한 리소스 정보가 없습니다."
  ],
  "本局 RP 赛车：{value}，飞宠：{value2}": [
    "RP kart: {value}; flying pet: {value2}",
    "이번 경기 RP 카트: {value}, 플라잉 펫: {value2}"
  ],
  "本局 RP 结果展示已取消。": [
    "The RP results display was cancelled.",
    "이번 경기 RP 결과 표시가 취소되었습니다."
  ],
  "本局 RP 结果不能重复展示。": [
    "The RP results cannot be displayed twice.",
    "이번 경기 RP 결과를 중복 표시할 수 없습니다."
  ],
  "本局 RP 结果展示已释放。": [
    "The RP results display has been disposed.",
    "이번 경기 RP 결과 표시가 해제되었습니다."
  ],
  "可以在设置菜单上对游戏进行设置": [
    "Adjust game settings in the Settings menu.",
    "설정 메뉴에서 게임 설정을 조정할 수 있습니다."
  ],
  " 车辆免费日": [
    "Free Kart Day",
    "프리데이"
  ],
  " 今日为大家特意准备了免费试车活动~！|大量豪车等待你试驾，详情请移动至商店进行确认！": [
    "Enjoy free test drives today!|Visit the shop to try a selection of great karts.",
    "프리데이 이벤트가 진행중입니다! 상점의 프리데이 탭에서 프리데이 아이템을 구매할 수 있습니다.|(구매한 아이템은 접속 종료시까지 사용 가능하며,| 재접속하면 다시 구매 가능합니다.)"
  ],
  "商店在完成指南之后即可使用。": [
    "Complete the guide to unlock the shop.",
    "상점은 배우기 완료 시 이용하실 수 있습니다."
  ],
  "无法获得活动奖励": [
    "Unable to receive the event reward",
    "이벤트 상품을 획득하지 못했습니다."
  ],
  "小屋/我的道具": [
    "My Room / My Items",
    "마이룸 가기"
  ],
  "游戏推荐": [
    "Recommended games",
    "프로모션"
  ],
  "这里是可以强化车辆的特殊空间。|利用改装魔方制作自己的强力赛车吧！": [
    "Upgrade your kart here.|Use tuning cubes to build a powerful kart of your own!",
    "카트 바디를 강화 시킬수 있는 공간입니다.|플로터를 이용하여 나만의 강력한 카트를 만들어 보세요~"
  ],
  "利用改装魔方制作自己的强力赛车吧！": [
    "Use tuning cubes to build a powerful kart of your own!",
    "플로터를 이용하여 나만의 강력한 카트를 만들어 보세요~"
  ],
  "试试在车手学校毕业吧！|会有丰富的礼物等着你。": [
    "Graduate from Rider School!|Plenty of rewards await you.",
    "라이더 스쿨을 수료해 보세요~!|다양한 선물이 기다리고 있습니다~!"
  ],
  "跑跑大富翁说明": [
    "Kart Monopoly Guide",
    "붐힐마블 설명"
  ],
  "跑跑世界之旅尽享跑跑大富翁无限乐趣|独特的趣味，丰盛的道具在等着诸位车手！|一定要牢牢记住跑跑大富翁中骰子的使用方法及说明": [
    "Travel the Kart world with Kart Monopoly!|Fun challenges and great items await you.|Remember to check the dice instructions before playing.",
    "카트라이더 속 세계여행|붐힐마블을 즐겨보세요!||색다른 재미, 풍성한 아이템이 라이더를|기다리고 있습니다.||붐힐마블 이용 방법과 주사위 설명을|확인하시고 꼭 기억하세요!"
  ],
  "使用方法": [
    "How to play",
    "이용 방법"
  ],
  "1.在主页面选择跑跑大富翁|2.在大厅选择跑跑大富翁|3.在迷你提示窗选择跑跑大富翁": [
    "1. Select Kart Monopoly on the main screen.|2. Select Kart Monopoly in the lobby.|3. Select Kart Monopoly in the notice window.",
    "1.메인화면 붐힐마블 선택!|2.로비 이벤트 버튼 선택!"
  ],
  "骰子使用说明": [
    "Using dice",
    "주사위 설명"
  ],
  "跑跑大富翁中的必需品-骰子|通过行驶中获取骰子后|挑战跑跑大富翁吧！": [
    "Dice are essential in Kart Monopoly!|Collect dice while racing|and take on Kart Monopoly.",
    "붐힐마블의 필수품 주사위!||주행 중 주사위를 얻어|붐힐마블에 도전하세요!"
  ],
  "古迹探险活动": [
    "Relic Expedition Event",
    "유물 조사단 이벤트!!"
  ],
  "寻宝之旅！|在古迹探险寻找乐趣吧！||世上仅此的|新的乐趣、惊心动魄的道具|在等着各位车手。||在参与古迹探险活动前|请务必先了解使用方法~！": [
    "Go on a treasure hunt!|Enjoy the Relic Expedition!||New adventures and exciting items|await every racer.||Read the instructions before joining|the Relic Expedition event!",
    "보물을 찾아 떠나는 여행!|유물 조사단 이벤트를 즐겨 보세요!||지금까지 듣지도 보지도 못한|새로운 재미, 짜릿한 아이템이|라이더 여러분을 기다리고 있습니다.||유물 조사단 이벤트 참여하기 전에|이용 방법을 꼭 확인하세요~!"
  ],
  "活动使用方法！": [
    "How to join the event",
    "이벤트 이용 방법!"
  ],
  "古迹探险必要道具|领取骰子挑战活动吧！|点击主界面中的活动按钮|选择古迹探险即可参与活动。": [
    "Collect the dice needed for the Relic Expedition!|Use them to join the challenge.|Select Events on the main screen,|then choose Relic Expedition.",
    "주행 중 유물 조사단 필수 아이템|주사위를 얻어 이벤트에 도전하세요!||주사위는 모든 모드에서|주행 중 정해진 확률로 획득할 수 있습니다.||유물 조사단 이벤트 참여는|메인 화면 및 로비 화면 이벤트 버튼을|선택하고 유물 조사단을 선택하면|이벤트에 참여할 수 있습니다."
  ],
  "跑跑大富翁": [
    "Kart Monopoly",
    "붐힐마블"
  ],
  "%s活动已结束。": [
    "The %s event has ended.",
    "%s 이벤트 기간이 종료되었습니다."
  ],
  "与[%s]成为了[%d]天情侣，发放了礼物。": [
    "You have been a couple with [%s] for [%d] days. A gift has been sent.",
    "[%s]님과 커플 [%d]일이 되어,|선물이 지급되었습니다."
  ],
  "在我的道具中升级情侣等级才可提升情侣纪念日。": [
    "Upgrade your couple level in My Items to advance your couple anniversary.",
    "내아이템에서 커플 등급업 카드를 사용하면,|커플 기념일이 계속 올라갑니다."
  ],
  "给赛道提供练习目标，每次完成练习目标时奖励道具。|可在特定赛道与多种角色进行赛道的胜负对决。": [
    "Complete practice goals on each track to receive items.|Race against different characters on selected tracks.",
    "트랙별로 연습 목표를 제공, 완료할 때마다 아이템을 지급합니다.\n또한, 이벤트 기간동안 진행되는 트랙 대결을 통해 특정 트랙에서 다양한 캐릭터와 승부를 겨룰 수 있습니다."
  ],
  "消耗500金币即可挑战赛道纪录排名。|赛道纪录每隔一段时间进行重置。|赛道纪录排名可在[排位计时赛]>[赛道排名]进行确认。": [
    "Spend 500 Lucci to challenge track rankings.|Records reset periodically.|Check rankings in [Ranked Time Attack] > [Track Rankings].",
    "500 루찌로 트랙별 기록 순위에 도전할 수 있습니다.\n측정된 각 트랙별 기록은 일정 기간에 한번씩 초기화되며,\n내 기록은 [홈페이지]>[내차고]>[기록실]에서 확인 가능합니다."
  ],
  "赛季期间内每周选定3个赛道进行竞争排位赛，|合算完成每个赛道获得的分数计算出每周排名，赛季排名。|根据每周，赛季结束时的排位等级发放对应奖励。": [
    "Race on three selected tracks each week during the season.|Track scores are combined for weekly and season rankings.|Rewards are awarded according to your rank at the end of each week and season.",
    "시즌 기간 동안 매주 세 가지 트랙이 선정되며, 각 트랙 완주 시|획득한 트랙 점수를 합산하여 주간 랭킹, 시즌 랭킹이 산정됩니다.|각 주차, 시즌 종료 시 랭킹 등급에 따른 보상이 지급됩니다."
  ],
  "挑战总数": [
    "Total attempts",
    "총 도전횟수"
  ],
  "胜利次数": [
    "Wins",
    "승리횟수"
  ],
  "大师级": [
    "Master",
    "마스터"
  ],
  "专业级": [
    "Professional",
    "로얄"
  ],
  "拥挤": [
    "Busy",
    "많음"
  ],
  "良好": [
    "Good",
    "보통"
  ],
  "进入房间": [
    "Enter room",
    "방 들어가기"
  ],
  "您的冠军赛统计": [
    "Your championship statistics",
    "님의 챔피언스 통계"
  ],
  "日期/时间": [
    "Date / time",
    "날짜/시간"
  ],
  "正在进行网络设置，请稍候进入": [
    "Configuring the network. Please wait before joining.",
    "네트웍 설정이 진행중입니다. 조금 뒤에 입장하세요."
  ],
  "删除录像记录": [
    "Delete replay record",
    "기록 지우기"
  ],
  "是否确定删除该录像记录": [
    "Delete this replay record?",
    "[내문서/카트라이더/라이더데이터]의 기록을 지웁니다. 정말 지우시겠습니까?"
  ],
  "等待同意状态": [
    "Awaiting approval",
    "승인 대기상태"
  ],
  "道具GP赛": [
    "Item Grand Prix",
    "아이템 그랑프리"
  ],
  "道具GP赛（强化）": [
    "Item Grand Prix (Enhanced)",
    "아이템 그랑프리 (강화)"
  ],
  "竞速GP赛": [
    "Speed Grand Prix",
    "스피드 그랑프리"
  ],
  "竞速GP赛（快速）": [
    "Speed Grand Prix (Fast)",
    "스피드 그랑프리 (빠름)"
  ],
  "竞速GP赛（高速）": [
    "Speed Grand Prix (Very Fast)",
    "스피드 그랑프리 (매우빠름)"
  ],
  "诸神之战GP赛": [
    "Battle of the Gods Grand Prix",
    "이벤트 그랑프리 - 스피드"
  ],
  "评定进度": [
    "Placement progress",
    "진행상황"
  ],
  "目前分数": [
    "Current score",
    "현재점수"
  ],
  "目前等级": [
    "Current rank",
    "현재등급"
  ],
  "我的等级": [
    "My rank",
    "내 등급"
  ],
  "预计排名": [
    "Expected ranking",
    "등급전 예상 순위"
  ],
  "最终排名": [
    "Final ranking",
    "최종 순위"
  ],
  "赛季结算奖励": [
    "Season rewards",
    "시즌 종료 보상"
  ],
  "下一等级可获得奖励": [
    "Next rank rewards",
    "다음 도달즉시 획득보상"
  ],
  "已获得最高等级奖励": [
    "Highest rank reward earned",
    "시즌 최고 보상 달성"
  ],
  "下一个等级奖励": [
    "Next rank reward",
    "다음 등급 보상"
  ],
  "当前等级获得奖励": [
    "Current rank reward",
    "획득 예정 보상"
  ],
  "以赛季最高分数为准|发放奖励。": [
    "Rewards are based on|your highest season score.",
    "시즌 최고 점수 기준으로|보상이 지급됩니다."
  ],
  "等级奖励": [
    "Rank rewards",
    "등급 보상"
  ],
  "开启时间: 每日 %s": [
    "Open daily: %s",
    "오픈시간: 매일 %s"
  ],
  "赛季结束奖励发放时间: %s %02d:%02d ~ %s %02d:%02d": [
    "Season reward period: %s %02d:%02d ~ %s %02d:%02d",
    "시즌 종료 보상획득 시간: %s %02d:%02d ~ %s %02d:%02d"
  ],
  "当前赛季结束": [
    "The current season has ended.",
    "등급전이 종료되었습니다."
  ],
  "获胜": [
    "Victory",
    "우 승"
  ],
  "金牌": [
    "Gold",
    "금메달"
  ],
  "银牌": [
    "Silver",
    "은메달"
  ],
  "铜牌": [
    "Bronze",
    "동메달"
  ],
  "高手": [
    "Expert",
    "프로"
  ],
  "上个赛季": [
    "Previous season",
    "지난 시즌"
  ],
  "非正常的重复登陆导致暂时无法进入GP模式，请稍候再试": [
    "Repeated abnormal entries have temporarily blocked Grand Prix access. Please try again later.",
    "정상적이지 않은 출입의 반복으로 인하여 잠시동안 |그랑프리 입장이 제한됩니다. 잠시 뒤에 시도해주세요."
  ],
  "非正常的重复登陆导致暂时无法进入等级赛，请稍候再试。": [
    "Repeated abnormal entries have temporarily blocked ranked races. Please try again later.",
    "정상적이지 않은 출입의 반복으로 인하여 잠시동안 |등급전 입장이 제한됩니다. 잠시 뒤에 시도해주세요."
  ],
  "获得初级驾照才能进入初级赛区": [
    "Earn a Junior License to enter the Junior channel.",
    "루키 라이센스를 취득해야만 루키 채널에 입장 할 수 있습니다."
  ],
  "无法创建房间，请稍候再试": [
    "Cannot create a room. Please try again later.",
    "방을 만들 수 없습니다. 잠시 후에 다시 시도해보세요."
  ],
  "无法入场，请稍后重试。": [
    "Cannot enter. Please try again later.",
    "입장할 수 없습니다. 잠시 후에 다시 시도해보세요."
  ],
  "排名": [
    "Rankings",
    "순위"
  ],
  "信息": [
    "Information",
    "대회 정보 보기"
  ],
  "选项": [
    "Options",
    "팀 설정"
  ],
  "GP赛玩法": [
    "Grand Prix Guide",
    "그랑프리 배우기"
  ],
  "GP赛开始": [
    "Start Grand Prix",
    "그랑프리 시작하기"
  ],
  "赛车装饰": [
    "Kart accessories",
    "카트치장"
  ],
  "未满足参与条件，无法参与。": [
    "You do not meet the entry requirements.",
    "그랑프리 입장조건을 만족하지 못하였습니다."
  ],
  "必须驾驶 %ws卡丁车才能进入GP模式": [
    "You must drive the %ws kart to enter Grand Prix.",
    "%ws 카트바디 탑승자만 입장 가능합니다."
  ],
  "必须装备 %ws道具才能进入GP模式": [
    "You must equip %ws to enter Grand Prix.",
    "%ws 아이템을 착용해야만 입장 가능합니다."
  ],
  "您现在拥有%ws道具，要装备好后进入GP模式吗？": [
    "You own %ws. Equip it and enter Grand Prix?",
    " 이 아이템을 현재 가지고 있습니다. 착용하고 입장하시겠습니까?"
  ],
  "必须拥有%ws道具才能进入GP模式": [
    "You must own %ws to enter Grand Prix.",
    "%ws 아이템이 있어야만 입장 가능합니다."
  ],
  "该GP模式只有女生才可以参加": [
    "This Grand Prix is only open to female players.",
    "이 그랑프리는 여성만 참가할 수 있습니다."
  ],
  "这里是网吧专用的GP模式，请到指定网吧才能参加": [
    "This Grand Prix requires a participating PC cafe.",
    "PC방 전용 그랑프리입니다. 가까운 PC방을 이용해 주세요."
  ],
  "必须先完成GP教程才能进行GP比赛": [
    "Complete the Grand Prix tutorial before racing.",
    "그랑프리 배우기를 끝까지 읽어야만 시작하실 수 있습니다."
  ],
  "GP积分为0的话将不能进入GP模式": [
    "You cannot enter Grand Prix with 0 GP points.",
    "GP가 0이 되어, 그랑프리에 더 이상 입장할 수 없습니다."
  ],
  "目前不是GP模式开放时间|请登录跑跑卡丁车官方网站查询相关信息": [
    "Grand Prix is currently closed.|Check the KartRider website for opening times.",
    "그랑프리 오픈 시간이 아닙니다.|카트라이더 홈페이지의 [공지사항] 란을 참고하세요."
  ],
  "目前不是等级赛开放时间|请留意跑跑卡丁车官网。": [
    "Ranked races are currently closed.|Check the KartRider website for details.",
    "등급전 오픈 시간이 아닙니다.|카트라이더 홈페이지의 [공지사항] 란을 참고하세요."
  ],
  "无法使用此车辆，|请使用其他竞速/道具车辆。": [
    "This kart cannot be used.|Choose another Speed or Item kart.",
    "입장이 제한된 카트바디입니다.|다른 스피드/아이템 카트바디를 착용해 주세요."
  ],
  "1vs1对战未开放。|请参考跑跑卡丁车官网公告。": [
    "1v1 battles are currently closed.|Check the KartRider website announcements.",
    "1vs1대전 오픈 시간이 아닙니다.|카트라이더 홈페이지의 [공지사항] 란을 참고하세요."
  ],
  "目前不是1vs1追逐赛的开放期间。|具体请参考官网[公告]": [
    "1v1 Pursuit is currently closed.|Check the official announcements for details.",
    "1vs1추격전 오픈 시간이 아닙니다.|카트라이더 홈페이지의 [공지사항] 란을 참고하세요."
  ],
  "不满足1vs1追逐赛的入场条件。": [
    "You do not meet the 1v1 Pursuit entry requirements.",
    "1vs1추격전 입장조건을 만족하지 못하였습니다."
  ],
  "%s持有量 ： %d个": [
    "%s owned: %d",
    "%s 보유량 : %d 개"
  ],
  "GP赛帮助": [
    "Grand Prix Help",
    "주간 그랑프리 도움말"
  ],
  "GP赛开放时间为每日10:00-23:59，每个人按照GP赛分数划分等级。|（参加过GP赛的玩家都将获得一份奖励）|* GP赛等级 *|- [2500分以上]金牌|- [2000分~2499分]银牌|- [1700分~1999分]铜牌|- [1500分~1699分]高手|- [0分~1499分]新手": [
    "Grand Prix is open daily from 10:00 to 23:59. Your GP score determines your rank.|All participants receive a reward.|* Grand Prix ranks *|- [2500+] Gold|- [2000–2499] Silver|- [1700–1999] Bronze|- [1500–1699] Expert|- [0–1499] Rookie",
    "매주 목요일 오전 10:00부터 차주 수요일 23:59까지 진행되는 주간 그랑프리는 달성 점수로 등급이 구분되며 등급에 따라 특별한 선물을 받을 수 있습니다.||(특별한 선물은 해당 주간 그랑프리 주행 기록이 있는 라이더만 받을 수 있습니다.)|| * 주간 그랑프리 등급 *|- [2500점 이상] 금메달 등급|- [2000점~2499점] 은메달 등급|- [1700점~1999점] 동메달 등급|- [1500~1699점] 프로 등급|- [0~1499점] 연습생 등급"
  ],
  "个人无限加速": [
    "Solo Unlimited Boost",
    "스피드 개인전 (무한 부스터)"
  ],
  "组队无限加速": [
    "Team Unlimited Boost",
    "스피드 팀전 (무한 부스터)"
  ],
  "个人真·无限加速": [
    "Solo True Unlimited Boost",
    "스피드 개인전 (진짜 무한 부스터)"
  ],
  "组队真·无限加速": [
    "Team True Unlimited Boost",
    "스피드 팀전 (진짜 무한 부스터)"
  ],
  "个人竞速(幽灵)": [
    "Solo Speed (Ghost)",
    "스피드 개인전(고스트)"
  ],
  "组队竞速(幽灵)": [
    "Team Speed (Ghost)",
    "스피드 팀전(고스트)"
  ],
  "个人竞速(幽灵/无限)": [
    "Solo Speed (Ghost / Unlimited)",
    "스피드 개인전(고스트/무한부스터)"
  ],
  "组队竞速(幽灵/无限)": [
    "Team Speed (Ghost / Unlimited)",
    "스피드 팀전(고스트/무한부스터)"
  ],
  "大富翁说明": [
    "Monopoly Guide",
    "Monopoly Guide"
  ],
  "大富翁世界之旅|畅游大富翁带来的无限欢乐|独特的趣味，丰富的道具|在等着诸位车手|一定要牢记|大富翁中骰子的使用方法及说明": [
    "Travel the Monopoly world|and enjoy endless fun.|Exciting items and unique challenges|await every racer.|Remember to check|the dice instructions.",
    "Travel the Monopoly world|and enjoy endless fun.|Exciting items and unique challenges|await every racer.|Remember to check|the dice instructions."
  ],
  "进入方法": [
    "How to enter",
    "How to enter"
  ],
  "1.提示窗口中点击开始来进入|2.主界面中选择大富翁图标": [
    "1. Click Start in the notice window.|2. Select the Monopoly icon on the main screen.",
    "1. Click Start in the notice window.|2. Select the Monopoly icon on the main screen."
  ],
  "骰子说明": [
    "Dice guide",
    "Dice guide"
  ],
  "骰子是大富翁中的必须品|通过任务或者活动可以获得|挑战大富翁吧！": [
    "Dice are essential for Monopoly.|Earn them through missions and events,|then take on the challenge!",
    "Dice are essential for Monopoly.|Earn them through missions and events,|then take on the challenge!"
  ],
  "您取消了进入GP赛。": [
    "You cancelled Grand Prix entry.",
    "그랑프리 입장을 취소하였습니다."
  ],
  "已取消进入等级赛。": [
    "Ranked race entry cancelled.",
    "등급전 입장을 취소하였습니다."
  ],
  "冠军赛统计": [
    "Championship statistics",
    "챔피언스 전적"
  ],
  "前往快速开始": [
    "Go to Quick Start",
    "빠른시작으로 이동"
  ],
  "进入等待室": [
    "Enter waiting room",
    "대기실로 바로 입장"
  ],
  "快速开始设置": [
    "Quick Start settings",
    "빠른시작 설정"
  ],
  "1vs1对战": [
    "1v1 Battle",
    "1vs1대전"
  ],
  "1vs1对战天梯榜": [
    "1v1 Leaderboard",
    "1vs1대전 랭킹 리스트"
  ],
  "1vs1模式 (标准速度)": [
    "1v1 Mode (Standard Speed)",
    "1vs1대전 (통합속도)"
  ],
  "1vs1追逐赛（标准速度）": [
    "1v1 Pursuit (Standard Speed)",
    "1vs1추격전 (통합속도)"
  ],
  "角色名": [
    "Racer name",
    "라이더 이름"
  ],
  "分数": [
    "Score",
    "점수"
  ],
  "战绩": [
    "Race history",
    "전적"
  ],
  "对战天梯榜": [
    "Battle leaderboard",
    "상위 랭커"
  ],
  "我的天梯榜": [
    "My leaderboard",
    "내 주변 랭커"
  ],
  "胜": [
    "Wins",
    "승"
  ],
  "负": [
    "Losses",
    "패"
  ],
  "显示排名前100人": [
    "Show the top 100 players",
    "상위랭커 100인 표시"
  ],
  "显示与我排名相近的10人": [
    "Show 10 players near my rank",
    "주변랭커 10인 표시"
  ],
  "由于连续退出，暂时无法进行匹配。|请在%s钟后重试。": [
    "Repeated exits have temporarily disabled matchmaking.|Try again in %s.",
    "연속 이탈로 인해 매칭 제한이 설정되었습니다.|%s후에 다시 시도해주세요."
  ],
  "请稍后重试。": [
    "Please try again later.",
    "잠시 후에 다시 시도해보세요."
  ],
  "无法查看战绩信息。": [
    "Cannot view race history.",
    "전적 정보를 가져올 수 없습니다."
  ],
  "1VS1 排名奖励": [
    "1v1 Ranking Rewards",
    "1vs1 최강자 전리품"
  ],
  "1VS1 追逐赛奖励": [
    "1v1 Pursuit Rewards",
    "1vs1 추격전 최강자 전리품"
  ],
  "第 %d 赛季  %s ~ %s": [
    "Season %d  %s ~ %s",
    "제 %d 시즌  %s ~ %s"
  ],
  "季前赛": [
    "Preseason",
    "프리 시즌"
  ],
  "我的战绩": [
    "My race history",
    "나의 전적"
  ],
  "俱乐部信息": [
    "Club information",
    "클럽 정보"
  ],
  "俱乐部等级": [
    "Club level",
    "클럽 레벨"
  ],
  "俱乐部人数": [
    "Club members",
    "클럽 인원"
  ],
  "俱乐部会员等级": [
    "Club member rank",
    "회원 등급"
  ],
  "我的活跃度": [
    "My activity",
    "나의 CS"
  ],
  "俱乐部徽章": [
    "Club emblem",
    "클럽 마크"
  ],
  "只有加入俱乐部的车手才能参加俱乐部赛。|享受俱乐部赛并获取活跃度，为俱乐部的成长做出贡献吧！": [
    "Join a club to enter club races.|Earn activity points through club races to help your club grow!",
    "클럽 레이싱은 클럽에 가입한 라이더들만 참여 가능합니다.|클럽 레이싱을 즐기고 CS를 획득해 클럽 성장에 기여해보세요!"
  ],
  "俱乐部竞速赛": [
    "Club Speed Race",
    "클럽 레이싱 스피드(통합)"
  ],
  "俱乐部道具赛": [
    "Club Item Race",
    "클럽 레이싱 아이템(통합)"
  ],
  "已取消俱乐部赛的入场。": [
    "Club race entry cancelled.",
    "클럽 레이싱 입장을 취소하였습니다."
  ],
  "现在不是俱乐部赛开放时间段，|请查看跑跑卡丁车官网。": [
    "Club races are currently closed.|Check the KartRider website for opening times.",
    "클럽 레이싱 오픈 시간이 아닙니다.|카트라이더 홈페이지의 [공지사항] 란을 참고하세요."
  ],
  "不满足俱乐部赛入场条件。": [
    "You do not meet the club race entry requirements.",
    "클럽 레이싱 입장조건을 만족하지 못하였습니다."
  ],
  "因过于频繁进出 |暂时无法进入俱乐部赛，请稍后再试。": [
    "Frequent entries and exits have temporarily blocked club races.|Please try again later.",
    "정상적이지 않은 출입의 반복으로 인하여 잠시동안 |클럽 레이싱 입장이 제한됩니다. 잠시 뒤에 시도해주세요."
  ],
  "必须加入俱乐部才能进行俱乐部比赛。 ": [
    "Join a club before entering club races.",
    "클럽 레이싱은 클럽에 가입하여야 플레이할 수 있습니다."
  ],
  "防御模式": [
    "Defense Mode",
    "막자모드"
  ],
  "* 完成任务后可挑战下一阶段任务。": [
    "* Complete a mission to unlock the next stage.",
    "* 미션을 완료하면 다음 미션에 도전할 수 있어요."
  ],
  "* 完成所有任务后，点击下方的“获得徽章”按钮。": [
    "* Complete all missions, then click Get Emblem below.",
    "* 모든 미션 완료 시, 하단의 '라이센스 획득' 버튼을 눌러주세요."
  ],
  "* 完成所有任务后，点击下方的“获得驾照”按钮。": [
    "* Complete all missions, then click Get License below.",
    "* 모든 미션을 완료한 후 아래 '라이선스 획득' 버튼을 눌러 주세요."
  ],
  "* 获得PRO驾照后可维持90天。": [
    "* The PRO License is valid for 90 days.",
    "* PRO 라이센스는 획득 후 90일 간 유지됩니다."
  ],
  "* 单数月的每月1号任务会进行重置，可更新驾照。": [
    "* Missions reset on the first day of odd-numbered months so you can renew your license.",
    "* 홀수 달 1일에 미션이 초기화되며, 라이센스 갱신이 가능합니다."
  ],
  "获得'%s'徽章，|获取PRO等级挑战资格吧！|获得徽章后开放PRO等级挑战任务。": [
    "Earn the '%s' emblem|to qualify for the PRO challenge!|PRO challenge missions unlock after you earn it.",
    "'%s' 엠블럼을 획득하고|PRO 등급 도전 자격을 획득하세요!|엠블럼을 획득하면 PRO 등급 도전 미션이 개방됩니다."
  ],
  "完成条件 1": [
    "Requirement 1",
    "달성 조건 1"
  ],
  "完成条件 2": [
    "Requirement 2",
    "달성 조건 2"
  ],
  "完成条件 3": [
    "Requirement 3",
    "달성 조건 3"
  ],
  "排位计时赛以标准为基准，|在%s内完成%s赛道": [
    "In Ranked Time Attack at Standard Speed,|finish within %s on %s.",
    "랭킹 타임 어택 통합 / 개인전 기준,|%s 트랙을 %s 이내에 완주"
  ],
  "我目前的记录": [
    "My current record",
    "현재 나의 기록"
  ],
  "PRO等级挑战资格审核": [
    "PRO Challenge Qualification",
    "PRO 등급 도전 자격 심사"
  ],
  "已获得徽章。": [
    "Emblem received.",
    "엠블럼을 획득하였습니다."
  ],
  "死斗模式": [
    "Team Deathmatch",
    "데스매치 팀전"
  ],
  "每个人都可使用的通行证。": [
    "A pass available to everyone.",
    "누구나 이용할 수 있는 패스입니다"
  ],
  "完成跑跑通行证任务，领取奖励吧！": [
    "Complete Kart Pass missions to earn rewards!",
    "카트 패스 퀘스트를 완료하고 보상을 획득해 보세요!"
  ],
  "持有豪华通行证时可使用的通行证。": [
    "Available with a Premium Pass.",
    "프리미엄권 보유 시 이용할 수 있는 패스입니다."
  ],
  "兑换豪华通行证，领取豪华通行证阶段奖励吧！": [
    "Get a Premium Pass to claim its level rewards!",
    "프리미엄권을 구매하고 프리미엄 패스 보상을 획득해 보세요!"
  ],
  "持有奢华通行证时可使用的通行证。": [
    "Available with a Luxury Pass.",
    "럭셔리권 보유 시 이용할 수 있는 패스입니다."
  ],
  "兑换奢华通行证，领取奢华通行证阶段奖励吧！": [
    "Get a Luxury Pass to claim its level rewards!",
    "럭셔리권을 구매하고 럭셔리 패스 보상을 획득해 보세요!"
  ],
  "持有特殊通行证时可使用的通行证。": [
    "Available with a Special Pass.",
    "스페셜권 보유 시 이용할 수 있는 패스입니다."
  ],
  "只有跑跑通行证达到满级且持有豪华通行证时可兑换，": [
    "Requires the maximum Kart Pass level and a Premium Pass.",
    "카트 패스 최고 레벨 달성 및 프리미엄권 보유 시 구매 가능하며,"
  ],
  "只有兑换特殊通行证，才可升级特殊通行证等级。": [
    "Purchase the Special Pass before increasing its level.",
    "스페셜 패스 레벨은 스페셜권을 구매한 후에 올릴 수 있습니다."
  ],
  "持有活动通行证时可使用的通行证。|": [
    "Available with an Event Pass.|",
    "이벤트권 보유 시 이용할 수 있는 패스입니다."
  ],
  "兑换活动通行证，领取活动通行证阶段奖励吧！": [
    "Get an Event Pass to claim its level rewards!",
    "이벤트권을 획득하고 이벤트 패스 보상을 획득해 보세요!"
  ],
  "活动通行证等级可通过获得活动兑换券来升级。": [
    "Increase your Event Pass level by obtaining event vouchers.",
    "이벤트 패스 레벨은 이벤트권을 획득한 후에 올릴 수 있습니다."
  ],
  "连接网吧时可使用的通行证。": [
    "Available while connected from a PC cafe.",
    "PC방 접속 시 이용할 수 있는 패스입니다."
  ],
  "满足网吧累计在线时间条件，领取最终奖励吧！": [
    "Reach the required PC cafe playtime to claim the final reward!",
    "PC방 누적 시간 조건을 달성하고 최종 보상을 획득해 보세요!"
  ],
  "即将到来": [
    "Coming soon",
    "COMING SOON"
  ],
  "是否移动至小屋确认我的道具？": [
    "Go to My Room to check your items?",
    "내 아이템 확인을 위해 마이룸으로 이동하시겠습니까?"
  ],
  "胜利排名": [
    "Win rankings",
    "승리 순위"
  ],
  "排名奖励": [
    "Ranking rewards",
    "순위 보상"
  ],
  "行驶能力值": [
    "Driving ability",
    "주행력"
  ],
  "显示前100名玩家排名，每隔一段时间自动进行更新。": [
    "The top 100 players are shown. Rankings update periodically.",
    "- 상위 100명의 순위가 표시됩니다."
  ],
  "显示的行驶能力值以玩家的最后一场比赛为准。": [
    "Driving ability is based on each player's latest race.",
    "- 주행력은 유저의 마지막 경기를 기준으로 표시됩니다."
  ],
  "- 每隔一段时间自动刷新排名。": [
    "- Rankings refresh periodically.",
    "- 순위는 일정 시간마다 갱신 됩니다."
  ],
  "车队经理人模式是一种可以与假想的对手进行对决的模式。": [
    "Team Manager mode lets you compete against simulated opponents.",
    "시뮬레이션 모드는 가상의 상대와 대결하는 모드입니다."
  ],
  "玩家需持有不同的≥4个角色和X代及之后的车辆才可入场。": [
    "Own at least four different characters and four karts with X or newer engines to enter.",
    "서로 다른 4개 이상의 캐릭터, 카트바디 보유 시 입장이 가능해요."
  ],
  "进入等待大厅后，请设置符合赛道的角色及车辆。": [
    "After entering the waiting room, choose characters and karts suited to the track.",
    "대기실 입장 후 트랙에 맞는 캐릭터와 카트바디를 설정해 주세요."
  ],
  "角色的状态值在0~100之间，\n状态值越高，赢得比赛胜利的概率越高。": [
    "Character condition ranges from 0 to 100.\nHigher condition increases the chance of winning.",
    "캐릭터는 0~100 사이의 컨디션이 있으며,\n컨디션이 높을수록 좋은 주행을 할 확률이 높습니다."
  ],
  "可通过推荐设置，自动设置道具。": [
    "Use recommended settings to equip items automatically.",
    "자동 추천 설정을 통해 자동으로 아이템을 설정하실 수 있습니다."
  ],
  "领跑和王牌容易取得领先位，\n防守和清道夫容易防守及干扰对手。": [
    "Runners and aces are suited to taking the lead.\nDefenders and sweepers are suited to defense and disruption.",
    "러너와 에이스는 상위 등수를 차지하기 쉬운 포지션이며,\n미들과 스위퍼는 중간~하위 등수를 지키기 쉬운 포지션입니다."
  ],
  "根据胜利、连胜次数获得道具奖励。": [
    "Earn item rewards for wins and winning streaks.",
    "승리, 연승 횟수에 따라 보상 아이템을 드려요."
  ],
  "可使用增益道具恢复角色状态、\n变更赛道以及增加可进行游戏次数。": [
    "Use buffs to restore character condition,\nchange tracks or increase available games.",
    "버프를 통해 캐릭터의 컨디션을 회복하거나,\n진행 트랙을 교체하거나, 게임 플레이 가능 횟수를 늘릴 수 있어요."
  ],
  "完成设置后开始游戏，可在观战模式下观看比赛情况。": [
    "Complete your setup and start the game to watch the race in spectator mode.",
    "설정 완료 후 게임을 시작하면 자동으로 레이스가 진행되며,\n옵저버 모드에서 게임 진행 상황을 관전하실 수 있어요."
  ],
  "车队经理人": [
    "Team Manager",
    "시뮬레이션"
  ],
  "玩家需持有≥4个角色和X代及之后的车辆。": [
    "You need at least four characters and four karts with X or newer engines.",
    "캐릭터 4개 이상, X엔진 이상의 카트바디 4대 이상이 필요합니다."
  ],
  "[第%d章 第%d赛季] %s ~ %s": [
    "[Chapter %d Season %d] %s ~ %s",
    "[챕터%d 시즌%d] %s ~ %s"
  ],
  "赛季预想排名": [
    "Expected season ranking",
    "시즌 예상 랭킹"
  ],
  "累计分数": [
    "Total score",
    "누적 점수"
  ],
  "每周": [
    "Weekly",
    "주차"
  ],
  "第%d周": [
    "Week %d",
    "%d주차"
  ],
  "%位": [
    "% place",
    "%위"
  ],
  "前%.2f%%": [
    "Top %.2f%%",
    "상위 %.2f%%"
  ],
  "第%d位 / 前%.2f%%": [
    "Rank %d / Top %.2f%%",
    "%d위 / 상위 %.2f%%"
  ],
  "第%d位|前%.2f%%": [
    "Rank %d|Top %.2f%%",
    "%d위|상위 %.2f%%"
  ],
  "第-位 / 前-%": [
    "Rank - / Top -%",
    "-위 / 상위 -%"
  ],
  "第-位|前-%": [
    "Rank -|Top -%",
    "-위|상위 -%"
  ],
  "[未反映]": [
    "[Not counted]",
    "[미반영]"
  ],
  "%d分": [
    "%d points",
    "%d점"
  ],
  "请在赛季进行期间完成每周选定的3个赛道！全部完成3个赛道时可获得额外分数奖励。": [
    "Finish the three selected tracks each week during the season! Complete all three to earn bonus points.",
    "시즌 기간 동안 매주 선정된 트랙 세 가지를 완주해 보세요!|세 가지 트랙 모두 완주 시 참여 보너스 점수가 지급됩니다."
  ],
  "合算完成每周3个赛道的分数与额外获得的分数计算出每周排名，|根据计算出的排名发放对应的每周奖励。": [
    "Weekly rankings combine the scores from three tracks and bonus points.|Weekly rewards are based on the resulting ranking.",
    "주간 랭킹은 매주 세 가지 트랙 점수에 참여 보너스를 합산하여|산정되며 해당 주차 종료 후 랭킹에 따른 주간 보상이 지급됩니다."
  ],
  "合算第1~第4周的分数计算出赛季排名，根据最终赛季排名发放对应的赛季奖励。": [
    "Scores from weeks 1–4 determine your season ranking and final season rewards.",
    "시즌 랭킹은 1~4주차 점수를 합산하여 산정되며 시즌 종료 후|랭킹에 따른 시즌 보상이 지급됩니다."
  ],
  "未完成每周的3个赛道时，该周的分数则不会反映在赛季排名中。": [
    "If you do not complete all three tracks, that week's score will not count toward the season ranking.",
    "세 가지 트랙을 모두 완주하지 않을 경우 해당 주차 점수는 시즌|랭킹에 합산되지 않습니다."
  ],
  "每隔一段时间自动更新排名，更新时间的差异可能会导致与实际排名的差异。": [
    "Rankings update periodically and may differ from the current standings.",
    "랭킹은 일정 시간마다 갱신되며, 갱신 시점 차이로 인해 실제 랭킹과|차이가 있을 수 있습니다."
  ],
  "当前车辆不适用于进行%s。|是否快速开始游戏？": [
    "Your current kart is not suited to %s.|Start a quick game anyway?",
    "%s 전에 적합하지 않은|카트바디를 탑승하고 있습니다.|빠른 시작을 진행하시겠습니까?"
  ],
  "未装备头饰。|是否继续进入等待大厅？": [
    "No headband equipped.|Enter the waiting room anyway?",
    "전자파밴드를 착용하지 않았습니다.|빠른 시작을 진행하시겠습니까?"
  ],
  "未装备气球。|是否继续进入等待大厅？": [
    "No balloon equipped.|Enter the waiting room anyway?",
    "풍선을 착용하지 않았습니다.|빠른 시작을 진행하시겠습니까?"
  ],
  "未装备头饰及气球。|是否继续进入等待大厅？": [
    "No headband or balloon equipped.|Enter the waiting room anyway?",
    "전자파밴드와 풍선을 착용하지 않았습니다.|빠른 시작을 진행하시겠습니까?"
  ],
  "开启时间": [
    "Opening time",
    "오픈시간"
  ],
  "每日": [
    "Daily",
    "매일"
  ],
  "每日 %02d:%02d ~ %02d:%02d": [
    "Daily %02d:%02d ~ %02d:%02d",
    "매일 %02d:%02d ~ %02d:%02d"
  ],
  "期间": [
    "Period",
    "기간"
  ],
  "※ 车辆限制：神秘车辆": [
    "※ Restricted kart: Mystery Kart",
    "※ 카트라넥, 카트라넥 X는 탑승이 불가합니다."
  ],
  "%d名([color:255 255 69 69]▲[/color]%d)": [
    "Rank %d ([color:255 255 69 69]▲[/color]%d)",
    "%d위([color:255 255 69 69]▲[/color]%d)"
  ],
  "%d名([color:255 27 176 254]▼[/color]%d)": [
    "Rank %d ([color:255 27 176 254]▼[/color]%d)",
    "%d위([color:255 27 176 254]▼[/color]%d)"
  ],
  "%d名(-)": [
    "Rank %d (-)",
    "%d위(-)"
  ],
  "-名(-)": [
    "Rank - (-)",
    "-위(-)"
  ],
  "前 %.2f%%": [
    "Top %.2f%%",
    "상위 %.2f%%"
  ],
  "前 - %": [
    "Top - %",
    "상위 - %"
  ],
  "统计中": [
    "Calculating",
    "집계중"
  ],
  " [color:255 151 172 197](剩下 [/color][color:255 27 176 254]%d[/color][color:255 151 172 197]天)[/color]": [
    " [color:255 151 172 197]([/color][color:255 27 176 254]%d[/color][color:255 151 172 197] days left)[/color]",
    " [color:255 151 172 197](남은 기간 [/color][color:255 27 176 254]%d[/color][color:255 151 172 197]일)[/color]"
  ],
  " [color:255 151 172 197](剩下 [/color][color:255 255 69 69]%d[/color][color:255 151 172 197]天)[/color]": [
    " [color:255 151 172 197]([/color][color:255 255 69 69]%d[/color][color:255 151 172 197] days left)[/color]",
    " [color:255 151 172 197](남은 기간 [/color][color:255 255 69 69]%d[/color][color:255 151 172 197]일)[/color]"
  ],
  "[color:255 232 53 42]王者[/color]": [
    "[color:255 232 53 42]Legend[/color]",
    "[color:255 232 53 42]레전드[/color]"
  ],
  "[color:255 13 139 160 ]钻石%d[/color]": [
    "[color:255 13 139 160 ]Diamond %d[/color]",
    "[color:255 13 139 160 ]마스터%d[/color]"
  ],
  "[color:255 118 114 210]铂金%d[/color]": [
    "[color:255 118 114 210]Platinum %d[/color]",
    "[color:255 118 114 210]프로%d[/color]"
  ],
  "[color:255 199 122 0]黄金%d[/color]": [
    "[color:255 199 122 0]Gold %d[/color]",
    "[color:255 199 122 0]아마추어%d[/color]"
  ],
  "[color:255 132 139 172]白银%d[/color]": [
    "[color:255 132 139 172]Silver %d[/color]",
    "[color:255 132 139 172]시니어%d[/color]"
  ],
  "[color:255 155 79 40]黄铜%d[/color]": [
    "[color:255 155 79 40]Bronze %d[/color]",
    "[color:255 155 79 40]주니어%d[/color]"
  ],
  "模式任务": [
    "Mode missions",
    "모드 미션"
  ],
  "任务1": [
    "Mission 1",
    "미션1"
  ],
  "任务2": [
    "Mission 2",
    "미션2"
  ],
  "每日奖励领取次数": [
    "Daily rewards claimed",
    "일일 보상 획득 횟수"
  ],
  "模式及任务每日0点刷新。": [
    "Modes and missions reset daily at midnight.",
    "모드 및 미션은 매일 0시에 변경됩니다."
  ],
  "任务奖励将发放至奖励箱中。": [
    "Mission rewards are sent to your reward box.",
    "미션달성 보상은 보상함으로 지급됩니다."
  ],
  "旗帜持有时间最长的车手获胜。": [
    "The racer who holds the flag longest wins.",
    "깃발을 획득한 상태로 가장 오랜 시간을 버틴 라이더가 승리하는 모드입니다."
  ],
  "将旗帜运送到目标点即可得分，限定时间内得分更高的队伍获胜。": [
    "Deliver the flag to the target to score. The team with the most points within the time limit wins.",
    "목표 지점에 깃발을 가져다 놓으면 점수를 획득하며, 제한 시간 동안 점수를 많이 획득한 팀이 승리하는 모드입니다."
  ],
  "2人组成1队，最多可由4支队伍参与的竞速赛模式。": [
    "A speed race for up to four teams of two players.",
    "2인씩 팀을 이뤄 최대 4개의 팀이 진행할 수 있는 스피드전 모드입니다."
  ],
  "2人组成1队，最多可由4支队伍参与的道具赛模式。": [
    "An item race for up to four teams of two players.",
    "2인씩 팀을 이뤄 최대 4개의 팀이 진행할 수 있는 아이템전 모드입니다."
  ],
  "以下是死亡竞赛团队战的描述。": [
    "Team Deathmatch mode description.",
    "데스 매치 팀전에 대한 설명입니다."
  ],
  "该模式仅出现以下道具：[香蕉]，[弹性陷阱]，[路障]，[盾牌]，[超级盾牌]。": [
    "Available items: Banana, Booby Trap, Barricade, Shield and Super Shield.",
    "[바나나],[부비트랩],[바리케이드],[실드],[슈퍼실드] 아이템만 등장하는 아이템전 모드입니다."
  ],
  "该模式仅出现以下道具：[香蕉]，[弹性陷阱]，[路障]，[超级盾牌]，[天使]。": [
    "Available items: Banana, Booby Trap, Barricade, Super Shield and Angel.",
    "[바나나],[부비트랩],[바리케이드],[슈퍼실드],[천사] 아이템만 등장하는 아이템전 모드입니다."
  ],
  "该模式仅出现以下道具：[水苍蝇]，[水炸弹]，[水地雷]，[盾牌]。": [
    "Available items: Water Wisp, Water Bomb, Water Mine and Shield.",
    "[물파리],[물폭탄],[물지뢰],[실드] 아이템만 등장하는 아이템전 모드입니다."
  ],
  "该模式仅出现以下道具：[水苍蝇]，[水炸弹]，[水地雷]，[盾牌]，[天使]。": [
    "Available items: Water Wisp, Water Bomb, Water Mine, Shield and Angel.",
    "[물파리],[물폭탄],[물지뢰],[실드],[천사] 아이템만 등장하는 아이템전 모드입니다."
  ],
  "该模式仅出现以下道具：[导弹]，[随机导弹]，[追踪导弹]，[盾牌]。": [
    "Available items: Missile, Random Missile, Homing Missile and Shield.",
    "[미사일],[랜덤미사일],[일등미사일],[실드] 아이템만 등장하는 아이템전 모드입니다."
  ],
  "该模式仅出现以下道具：[导弹]，[随机导弹]，[追踪导弹]，[盾牌]，[天使]。": [
    "Available items: Missile, Random Missile, Homing Missile, Shield and Angel.",
    "[미사일],[랜덤미사일],[일등미사일],[실드],[천사] 아이템만 등장하는 아이템전 모드입니다."
  ],
  "该模式仅出现以下道具：[加速器]，[超级加速器]，[磁铁]，[警灯]，[超级盾牌]。": [
    "Available items: Booster, Super Booster, Magnet, Siren and Super Shield.",
    "[부스터],[슈퍼부스터],[자석],[사이렌],[슈퍼실드] 아이템만 등장하는 아이템전 모드입니다."
  ],
  "该模式仅出现以下道具：[加速器]，[超级加速器]，[磁铁]，[警灯]。": [
    "Available items: Booster, Super Booster, Magnet and Siren.",
    "[부스터],[슈퍼부스터],[자석],[사이렌] 아이템만 등장하는 아이템전 모드입니다."
  ],
  "进行": [
    "Play",
    "플레이"
  ],
  "第%d名以内完成比赛": [
    "Finish in the top %d",
    "%d 이내 완주"
  ],
  "个人打水仗赛": [
    "Solo Water Fight",
    "물싸움 개인전"
  ],
  "组队打水仗赛": [
    "Team Water Fight",
    "물싸움 팀전"
  ],
  "个人导弹赛": [
    "Solo Missile Race",
    "미사일 개인전"
  ],
  "组队导弹赛": [
    "Team Missile Race",
    "미사일 팀전"
  ],
  "个人地板赛": [
    "Solo Ground Item Race",
    "바닥 개인전"
  ],
  "组队地板赛": [
    "Team Ground Item Race",
    "바닥 팀전"
  ],
  "个人加速赛": [
    "Solo Boost Race",
    "가속 개인전"
  ],
  "组队加速赛": [
    "Team Boost Race",
    "가속 팀전"
  ],
  "* 完成训练任务，即可进行下一项训练。": [
    "* Complete the training mission to unlock the next lesson.",
    "* 트레이닝 미션을 클리어하면 다음 가이드를 진행할 수 있습니다."
  ],
  "* 完成所有训练项目后，点击最终奖励按钮，": [
    "* After completing all lessons, click Final Reward",
    "* 모든 트레이닝 항목을 완료하면 최종 보상 버튼을 클릭하여"
  ],
  "即可领取训练完成奖励。": [
    "to claim your training completion reward.",
    "트레이닝 완료 보상을 받을 수 있습니다."
  ],
  "队伍随机分配": [
    "Random teams",
    "무작위 팀 배정"
  ],
  "队伍随机分配!": [
    "Random teams!",
    "무작위 팀 배정!"
  ],
  "联机前端域名列表必须包含完整的 HTTP(S) 来源，不含路径或末尾斜杠。": [
    "Client origins must be complete HTTP(S) origins without paths or trailing slashes.",
    "클라이언트 출처는 경로나 끝 슬래시가 없는 완전한 HTTP(S) 출처여야 합니다."
  ],
  "当前网页域名与联机前端配置不匹配。": [
    "This website's origin does not match the multiplayer configuration.",
    "현재 웹사이트 출처가 멀티플레이 설정과 일치하지 않습니다."
  ],
  "生产版尚未配置联机后端地址，或网站门禁拦截了 /multiplayer-config.js。请通过门禁后刷新网页。": [
    "The multiplayer server address is not configured, or site access protection blocked /multiplayer-config.js. Complete site access and refresh.",
    "멀티플레이 서버 주소가 설정되지 않았거나 사이트 접근 제한이 /multiplayer-config.js를 차단했습니다. 사이트 접근을 완료한 후 새로고침하세요."
  ],
  "联机后端地址必须是完整的 HTTP(S) 域名，不含路径。": [
    "The multiplayer server address must be a complete HTTP(S) origin without a path.",
    "멀티플레이 서버 주소는 경로가 없는 완전한 HTTP(S) 출처여야 합니다."
  ],
  "HTTPS 网页必须连接 HTTPS 联机后端。": [
    "HTTPS pages require an HTTPS multiplayer server.",
    "HTTPS 페이지는 HTTPS 멀티플레이 서버에 연결해야 합니다."
  ],
  "坐标瞬移": [
    "teleporting",
    "순간 이동"
  ],
  "移动速度异常": [
    "abnormal movement speed",
    "이동 속도 이상"
  ],
  "游戏时钟加速": [
    "accelerated game clock",
    "게임 시계 가속"
  ],
  "赛道进度异常": [
    "abnormal track progress",
    "트랙 진행 이상"
  ],
  "圈数异常": [
    "abnormal lap count",
    "랩 수 이상"
  ],
  "完赛时间异常": [
    "abnormal finish time",
    "완주 시간 이상"
  ],
  "未跑完赛道就完赛": [
    "finishing without completing the track",
    "트랙을 완주하지 않고 경기 종료"
  ],
  "道具箱拾取过快": [
    "collecting item boxes too quickly",
    "아이템 상자를 너무 빠르게 획득"
  ],
  "数据异常": [
    "invalid data",
    "데이터 이상"
  ],
  "服务器检测到异常操作（{value}），你已被移出比赛并断开联机。如有疑问请联系管理员。": [
    "The server detected unusual behavior ({value}). You have been removed from the race and disconnected. Contact the administrator if you need help.",
    "서버가 비정상적인 동작({value})을 감지하여 경기에서 퇴장하고 연결이 종료되었습니다. 문의 사항은 관리자에게 연락하세요."
  ],
  "多人大厅": [
    "Multiplayer lobby",
    "멀티플레이 로비"
  ],
  "暂无可用的游戏服务器。": [
    "No game server is currently available. ",
    "현재 이용 가능한 게임 서버가 없습니다. "
  ],
  "游戏服务器列表格式无效。": [
    "Invalid game server list format.",
    "게임 서버 목록 형식이 유효하지 않습니다."
  ],
  "入场票据格式无效。": [
    "Invalid entry ticket format.",
    "입장권 형식이 유효하지 않습니다."
  ],
  "入场票据与所选游戏服务器不符。": [
    "The entry ticket does not match the selected game server.",
    "입장권이 선택한 게임 서버와 일치하지 않습니다."
  ],
  "已满": [
    "Full",
    "정원 초과"
  ],
  "需要 HTTPS": [
    "HTTPS required",
    "HTTPS 필요"
  ],
  "连接失败": [
    "Connection failed",
    "연결 실패"
  ],
  "所有游戏服务器均已满，请稍后再试。": [
    "All game servers are full. Please try again later.",
    "모든 게임 서버가 가득 찼습니다. 잠시 후 다시 시도하세요."
  ],
  "在线的游戏服务器未启用 HTTPS，HTTPS 网页无法连接（请为游戏服务器配置 https:// 地址）。": [
    "The online game servers do not support HTTPS and cannot be reached from an HTTPS page. Configure https:// addresses for them.",
    "접속 중인 게임 서버가 HTTPS를 사용하지 않아 HTTPS 페이지에서 연결할 수 없습니다. 서버에 https:// 주소를 설정하세요."
  ],
  "未启用 HTTPS（HTTPS 网页无法连接，请为游戏服务器配置 https:// 地址）": [
    "without HTTPS (unreachable from HTTPS pages; configure https:// server addresses)",
    "HTTPS 미사용 (HTTPS 페이지에서 연결할 수 없습니다. 서버에 https:// 주소를 설정하세요)"
  ],
  "刚才无法进入所选游戏服务器，请稍后再试。": [
    "The selected game server could not be joined. Please try again later.",
    "선택한 게임 서버에 입장하지 못했습니다. 잠시 후 다시 시도하세요."
  ],
  "刚才无法进入": [
    "could not be joined",
    "입장 실패"
  ],
  "{value}在线的游戏服务器中，{value2}。": [
    "{value}Among the online servers: {value2}.",
    "{value}접속 중인 서버 상태: {value2}."
  ],
  "{value} 台{value2}": [
    "{value} {value2}",
    "{value}대 {value2}"
  ],
  "游戏服务器地址必须是完整的 HTTP(S) 域名，不含路径。": [
    "The game server address must be a complete HTTP(S) origin without a path.",
    "게임 서버 주소는 경로가 없는 완전한 HTTP(S) 출처여야 합니다."
  ],
  "HTTPS 网页必须连接 HTTPS 游戏服务器。": [
    "HTTPS pages require HTTPS game servers.",
    "HTTPS 페이지는 HTTPS 게임 서버에 연결해야 합니다."
  ],
  "无法连接数据服务，请检查后端服务。": [
    "Cannot connect to the data service. Please check the server.",
    "데이터 서비스에 연결할 수 없습니다. 서버를 확인하세요."
  ],
  "联机后端尚未更新到多服务器版本，请同步更新后端。": [
    "The multiplayer backend does not support multiple servers yet. Please update it.",
    "멀티플레이 서버가 다중 서버 버전으로 업데이트되지 않았습니다. 서버를 업데이트하세요."
  ],
  "所选游戏服务器不可用。": [
    "The selected game server is unavailable.",
    "선택한 게임 서버를 이용할 수 없습니다."
  ],
  "比赛加载画面资源失败：{value}": [
    "Could not load race loading-screen resources: {value}",
    "경기 로딩 화면 리소스를 불러오지 못했습니다: {value}"
  ],
  "队伍随机分配展示已取消。": [
    "The random-team presentation was cancelled.",
    "무작위 팀 배정 표시가 취소되었습니다."
  ],
  "本局开始展示已取消。": [
    "The race start presentation was cancelled.",
    "이번 경기 시작 표시가 취소되었습니다."
  ],
  "本局飞宠预读已取消。": [
    "Flying pet preloading was cancelled for this race.",
    "이번 경기 플라잉 펫 사전 로딩이 취소되었습니다."
  ],
  "本局已结束。": [
    "This race has ended.",
    "이번 경기가 종료되었습니다."
  ],
  "返房同步失败：{value}": [
    "Could not sync the return to the room: {value}",
    "방 복귀 동기화 실패: {value}"
  ],
  "比赛加载失败：{value}": [
    "Race loading failed: {value}",
    "경기 로딩 실패: {value}"
  ],
  "多人游戏房间": [
    "Multiplayer room",
    "멀티플레이 방"
  ],
  "挡人房间缺少 {value} 原件。": [
    "The Blocker room is missing the original {value} asset.",
    "블로커 방에 원본 {value} 리소스가 없습니다."
  ],
  "挡人房间缺少限制时间原件。": [
    "The Blocker room is missing the time-limit asset.",
    "블로커 방에 제한 시간 리소스가 없습니다."
  ],
  "RP {value} 无效。": [
    "Invalid RP {value}.",
    "RP {value}이(가) 유효하지 않습니다."
  ],
  "RP 场景相机超出已核实的 P3553 分支。": [
    "The RP scene camera does not match the supported P3553 layout.",
    "RP 장면 카메라가 지원되는 P3553 구성과 일치하지 않습니다."
  ],
  "RP 场景窗口尺寸无效。": [
    "Invalid RP scene window dimensions.",
    "RP 장면 창 크기가 유효하지 않습니다."
  ],
  "RP 缺少原版结果窗口。": [
    "The original RP results window is missing.",
    "원본 RP 결과 창이 없습니다."
  ],
  "RP 缺少原版开箱/欧非结果资源。": [
    "Original RP box-opening or result assets are missing.",
    "원본 RP 상자 열기 또는 결과 리소스가 없습니다."
  ],
  "飞宠：{value}": [
    "Flying pet: {value}",
    "플라잉 펫: {value}"
  ],
  "换图提示缺少原版 message 标签": [
    "The track-change notice is missing its message label",
    "트랙 변경 알림에 메시지 라벨이 없습니다"
  ],
  "换图提示原版文字缺失：{value}": [
    "Original track-change notice text is missing: {value}",
    "원본 트랙 변경 알림 문구가 없습니다: {value}"
  ],
  "自动准备已开启。": [
    "Auto Ready enabled.",
    "자동 준비가 켜졌습니다."
  ],
  "自动准备已关闭。": [
    "Auto Ready disabled.",
    "자동 준비가 꺼졌습니다."
  ],
  "个人标准": [
    "Solo Standard",
    "개인전 (일반)"
  ],
  "组队标准": [
    "Team Standard",
    "팀전 (일반)"
  ],
  "标准个人RP": [
    "Solo RP (Standard)",
    "RP 개인전 (일반)"
  ],
  "标准组队RP": [
    "Team RP (Standard)",
    "RP 팀전 (일반)"
  ],
  "无限个人RP": [
    "Solo RP (Unlimited Boost)",
    "RP 개인전 (무한 부스터)"
  ],
  "无限组队RP": [
    "Team RP (Unlimited Boost)",
    "RP 팀전 (무한 부스터)"
  ],
  "个人抓地": [
    "Solo Grip",
    "그립 개인전"
  ],
  "组队抓地": [
    "Team Grip",
    "그립 팀전"
  ]
};
