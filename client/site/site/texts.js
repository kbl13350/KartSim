// The words of the site in English and Korean, by the Chinese ones in index.html and site.js, as in the game's
// src/i18n/locale.ts. A sentence with a link or a key in it comes in pieces: these keep their own spaces, and a piece may be
// empty. Names of tracks and of what the keys do are the game's (src/i18n/catalogs/). tests/site-languages.test.mjs finds
// what is missing here and what is no longer used.
export const texts = {
  // the head
  "KartSim - 点开网页就能跑的卡丁车": ["KartSim - Kart racing in your browser", "KartSim - 웹에서 바로 달리는 카트 레이싱"],
  "KartSim 有竞速赛、道具赛和 803 条赛道。网页版与 Windows、Mac、安卓和 iOS 客户端共用一个账号。": [
    "KartSim has speed races, item races and 803 tracks. Use one account in your browser and on Windows, Mac, Android and iOS.",
    "KartSim에서 스피드전과 아이템전, 803개 트랙을 즐겨 보세요. 웹과 Windows, Mac, Android, iOS에서 같은 계정으로 플레이할 수 있어요."],
  "竞速赛、道具赛、803 条赛道。用浏览器直接玩，或下载 Windows、Mac、安卓和 iOS 客户端。": [
    "Speed races, item races and 803 tracks. Play in your browser or download KartSim for Windows, Mac, Android or iOS.",
    "스피드전, 아이템전, 803개 트랙. 브라우저에서 바로 플레이하거나 Windows, Mac, Android, iOS용 클라이언트를 다운로드하세요."],

  // the top bar
  "跳到正文": ["Skip to content", "본문으로 건너뛰기"],
  "KartSim 首页": ["KartSim home", "KartSim 홈"],
  "本页": ["On this page", "이 페이지"],
  "赛道": ["Tracks", "트랙"],
  "下载": ["Download", "다운로드"],
  "操作": ["Controls", "조작법"],
  "常见问题": ["FAQ", "자주 묻는 질문"],
  "语言": ["Language", "언어"],
  "开始玩": ["Play", "플레이"],

  // the first screen
  "七辆卡丁车排在起跑线上，车手们盯着前方。": ["Seven karts lined up on the starting line, their riders looking ahead.", "출발선에 늘어선 카트 일곱 대. 라이더들이 앞을 바라보고 있다."],
  "点开网页，": ["Open the page.", "페이지만 열면"],
  "就能开跑。": ["Start racing.", "바로 출발."],
  "漂移、喷射、扔道具，和其他车手实时比赛。网页版与 Windows、Mac、安卓和 iOS 客户端共用一个账号。": [
    "Drift, boost and throw items as you race other players live. Use one account in your browser and on Windows, Mac, Android and iOS.",
    "드리프트하고 부스터를 쓰고 아이템을 던지며 실시간으로 겨뤄 보세요. 웹과 Windows, Mac, Android, iOS에서 같은 계정으로 플레이할 수 있어요."],
  "网页直接玩": ["Play in browser", "웹에서 바로 플레이"],
  "下载客户端": ["Download the client", "클라이언트 다운로드"],
  "漂移": ["Drift", "드리프트"],
  "喷射": ["Nitro", "부스터"],
  "领头这辆车当时按下的键。城镇 高速公路，全程 1:38.288，AI 车手驾驶。": [
    "The keys pressed in the leading kart. Village Highway, finished in 1:38.288 by an AI driver.",
    "선두 카트가 그 순간 누른 키예요. 빌리지 고가의 질주, 완주 기록 1:38.288, AI 라이더의 주행."],
  "暂停画面": ["Pause film", "영상 멈추기"],
  "播放画面": ["Play film", "영상 재생"],

  // the tracks
  "803 条赛道，从冰洞开到太空": ["803 tracks, from ice caves to outer space", "얼음 동굴에서 우주까지, 803개 트랙"],
  "前面的赛道": ["Previous tracks", "이전 트랙"],
  "后面的赛道": ["More tracks", "다음 트랙"],
  "赛道画面，可以左右滚动": ["Pictures of tracks, scroll sideways", "트랙 화면, 좌우로 스크롤할 수 있음"],
  "冰面上的赛车，身后是冰山和冰洞。": ["A kart on the ice, with icebergs and an ice cave behind it.", "빙판 위의 카트와 그 뒤로 보이는 빙산과 얼음 동굴."],
  "冰河": ["Ice", "아이스"],
  "企鹅小镇": ["Penguin Village", "펭귄 마을"],
  "赛道边站着绿色和紫色的恐龙。": ["Green and purple dinosaurs beside the track.", "트랙 옆에 서 있는 초록색과 보라색 공룡."],
  "侏罗纪": ["Jurassic", "쥐라기"],
  "进击的恐龙村": ["Dinosaur Village", "디노 마을의 초대"],
  "夜里的城市街道，路面亮着蓝光。": ["City streets at night, the road glowing blue.", "파란빛으로 빛나는 밤의 도시 도로."],
  "月光之城": ["Moonhill", "문힐시티"],
  "都市风情": ["City Sights", "도시의 두 얼굴"],
  "太空站里的蓝色跑道。": ["A blue track inside a space station.", "우주 정거장 안의 파란 트랙."],
  "太空": ["Northeu", "노르테유"],
  "回旋走廊": ["Winding Corridor", "허공의 갈림길"],
  "木头搭的海盗码头。": ["A pirate dock built of wood.", "나무로 지은 해적 부두."],
  "海盗": ["Pirate", "해적"],
  "眩晕码头": ["Dizzy Docks", "어질어질 부둣가"],
  "沙滩上的木门和搁浅的船。": ["A wooden gate and a stranded ship on the beach.", "모래사장 위의 나무 문과 좌초한 배."],
  "深渊之都": ["Abyss", "어비스"],
  "深海之路": ["Deep Sea Road", "바다 속으로"],
  "积木搭成的彩色小镇。": ["A colourful town built of blocks.", "블록으로 쌓은 알록달록한 마을."],
  "像素世界": ["Nemo", "네모"],
  "像素村镇": ["Block Village", "네모난 마을"],
  "红色岩壁之间的矿山赛道。": ["A mine track between walls of red rock.", "붉은 암벽 사이의 광산 트랙."],
  "矿山": ["Mine", "광산"],
  "瀑布": ["Waterfall", "떨어지는 폭포수"],
  "白色山峰和松树之间的石桥。": ["A stone bridge between white peaks and pine trees.", "하얀 봉우리와 소나무 사이의 돌다리."],
  "刀剑": ["Sword", "도검"],
  "云中峡谷": ["Cloud Canyon", "구름의 협곡"],
  "海边城市的起伏路面。": ["A rolling road through a city by the sea.", "바닷가 도시의 굽이치는 도로."],
  "滨海大道": ["Beach", "비치"],
  "风景": ["Scenic Drive", "해변 드라이브"],

  // the downloads
  "网页或客户端，账号通用": ["Browser or client, one account", "웹이든 클라이언트든 계정은 하나"],
  "网页版免安装，功能最全。四个平台的客户端目前都是测试版，可以和网页版玩家在同一个房间比赛。": [
    "The web version has the most features and needs no installation. The clients for all four platforms are in beta and share race rooms with web players.",
    "웹 버전은 설치가 필요 없고 기능이 가장 많아요. 네 플랫폼의 클라이언트는 모두 베타 버전이며 웹 플레이어와 같은 방에서 경주할 수 있어요."],
  "网页版": ["Web", "웹 버전"],
  "推荐用电脑上的 Chrome 或 Edge": ["Best in Chrome or Edge on a computer", "PC의 Chrome 또는 Edge 권장"],
  "不用下载": ["No download", "다운로드 불필요"],
  "直接玩": ["Play now", "바로 플레이"],
  "macOS 12 或更新，Apple 芯片（M1 起）": ["macOS 12 or later, Apple silicon (M1 or newer)", "macOS 12 이상, Apple Silicon(M1 이상)"],
  "安卓": ["Android", "Android"],
  "Android 8.0 或更新，64 位手机和平板": ["Android 8.0 or later, 64-bit phones and tablets", "Android 8.0 이상, 64비트 휴대폰과 태블릿"],
  "Windows 10 或更新，64 位": ["Windows 10 or later, 64-bit", "Windows 10 이상, 64비트"],
  "iPhone、iPad": ["iPhone, iPad", "iPhone, iPad"],
  "iOS 16 或更新": ["iOS 16 or later", "iOS 16 이상"],
  "使用临时签名，未经 Apple 公证。": ["The app has an ad hoc signature. Apple has not notarized it.", "임시 서명된 앱으로, Apple 공증을 받지 않았어요."],
  "APK 已使用正式发布密钥签名。": ["The APK is signed with the release key.", "정식 출시 키로 서명된 APK예요."],
  "此版本未使用发行证书签名。": ["This build has no publisher signature.", "이 버전에는 게시자 서명이 없어요."],
  "IPA 未签名，请自行签名后再安装。": ["This IPA is unsigned. Sign it yourself before installing.", "서명되지 않은 IPA예요. 직접 서명한 후 설치하세요."],
  "正在获取链接…": ["Loading…", "불러오는 중…"],
  "暂时无法下载": ["Unavailable", "다운로드 불가"],
  "下载 IPA": ["Download IPA", "IPA 다운로드"],
  "你的设备": ["Your device", "내 기기"],
  "下载 {name} 客户端": ["Download the {name} client", "{name} 클라이언트 다운로드"],
  "下载 Mac 客户端": ["Download for Mac", "Mac용 다운로드"],
  "下载安卓客户端": ["Download for Android", "Android용 다운로드"],
  "下载 iOS 客户端": ["Download for iOS", "iOS용 다운로드"],
  "下载 Windows 客户端": ["Download for Windows", "Windows용 다운로드"],
  "{system} 或更新": ["{system} or later", "{system} 이상"],
  "{system} 或更新，{chip}": ["{system} or later, {chip}", "{system} 이상, {chip}"],
  "Apple 芯片（M1 起）": ["Apple silicon (M1 or newer)", "Apple Silicon(M1 이상)"],
  "64 位手机和平板": ["64-bit phones and tablets", "64비트 휴대폰과 태블릿"],
  "64 位": ["64-bit", "64비트"],
  "客户端版本 {version}": ["Client version {version}", "클라이언트 버전 {version}"],
  "客户端版本 {version}，{day}发布": ["Client version {version}, released {day}", "클라이언트 버전 {version}, {day} 배포"],

  // the first start of a client
  "Mac 第一次打开": ["First start on a Mac", "Mac에서 처음 열 때"],
  "解压下载的 zip，把 KartClient 拖进“应用程序”。": ["Unpack the zip and drag KartClient into Applications.", "내려받은 zip의 압축을 풀고 KartClient를 ‘응용 프로그램’으로 옮기세요."],
  "双击打开。系统会说无法验证开发者，先点“完成”关掉。": [
    "Double-click it. macOS will say it could not verify the app. Click “Done” to close the message.",
    "더블 클릭해 여세요. 앱을 확인할 수 없다는 메시지가 나오면 ‘완료’를 눌러 닫으세요."],
  "打开“系统设置 → 隐私与安全性”，在最下面点“仍要打开”，再输入这台 Mac 的密码。以后就能正常双击。": [
    "Go to System Settings → Privacy & Security, click “Open Anyway” at the bottom and enter the password of this Mac. From then on a double-click is enough.",
    "‘시스템 설정 → 개인정보 보호 및 보안’ 맨 아래에서 ‘그래도 열기’를 누르고 이 Mac의 암호를 입력하세요. 다음부터는 더블 클릭만 하면 열려요."],
  "安卓第一次安装": ["First install on Android", "Android에 처음 설치할 때"],
  "用手机浏览器下载，点开下载好的 apk。": ["Download the apk in your phone's browser, then tap it.", "휴대폰 브라우저로 내려받은 apk를 누르세요."],
  "系统问能不能安装未知应用时，允许这个浏览器。": ["When Android asks about installing unknown apps, allow it for this browser.", "출처를 알 수 없는 앱 설치를 물으면 이 브라우저에 허용해 주세요."],
  "装好以后可以在系统设置里把这个权限关掉。": ["You can turn that permission off again in the system settings afterwards.", "설치가 끝나면 시스템 설정에서 이 권한을 다시 꺼도 돼요."],
  "安装以后还会下载": ["More downloads after installing", "설치 후 추가 다운로드"],
  "第一次打开客户端需要联网下载启动资源，建议连上 Wi-Fi。以后启动时会自动检查更新。赛道、车和角色在第一次用到时下载，之后留在你的设备上。": [
    "The first time you open the client, you’ll need an internet connection to download the files it needs to start. We recommend Wi-Fi. After that, the client checks for updates each time you open it. Tracks, karts and characters download the first time you use them and stay on your device.",
    "클라이언트를 처음 실행할 때는 인터넷에 연결해 시작에 필요한 파일을 다운로드해야 해요. Wi-Fi 사용을 권장해요. 이후에는 실행할 때마다 자동으로 업데이트를 확인해요. 트랙과 카트, 캐릭터는 처음 사용할 때 다운로드되어 기기에 저장돼요."],

  // the keys
  "怎么开": ["How to drive", "조작 방법"],
  "表中是网页版的默认键位，可在游戏设置里调整。Mac 和 Windows 客户端也可按手柄的 Start 键暂停。": [
    "These are the default web controls. You can change them in the game settings. On Mac and Windows, you can also press Start on a gamepad to pause.",
    "웹 버전의 기본 조작법이에요. 게임 설정에서 바꿀 수 있어요. Mac과 Windows에서는 게임패드의 Start 버튼으로도 일시 정지할 수 있어요."],
  "键盘": ["Keyboard", "키보드"],
  "手柄": ["Gamepad", "게임패드"],
  "驾驶": ["Driving", "주행"],
  "方向键": ["Arrow keys", "방향키"],
  "左摇杆，A 油门，B 倒车": ["Left stick, A to accelerate, B to reverse", "왼쪽 스틱, A 가속, B 후진"],
  "喷射、用道具": ["Nitro, use item", "부스터, 아이템 사용"],
  "超负荷": ["Exceed", "익시드"],
  "空格": ["Space", "스페이스"],
  "或": [" or ", " 또는 "],
  "交换道具": ["Swap items", "아이템 교체"],
  "复位": ["Reset position", "위치 초기화"],
  "暂停": ["Pause", "일시 정지"],
  "没有": ["None", "없음"],
  "起步加速": ["Start boost", "출발 부스터"],
  "在 GO 亮起前后 0.1 秒内按下油门。一直按着不放反而没有。": [
    "Press accelerate within 0.1 seconds of GO lighting up. Holding it down the whole time gives you nothing.",
    "GO가 켜지는 순간 앞뒤 0.1초 안에 가속 키를 누르세요. 계속 누르고 있으면 발동하지 않아요."],
  "第一次漂移": ["Your first drift", "첫 드리프트"],
  "进弯前按住方向再点一下 Shift，车头甩过去就回正。氮气条满了会存下一管，直道上按 Ctrl 放掉。": [
    "Before the corner, hold the direction and tap Shift, then steer straight once the nose has swung round. A full nitro bar is saved as one boost: use it on a straight with Ctrl.",
    "코너에 들어가기 전에 방향키를 누른 채 Shift를 톡 누르고, 차 머리가 돌아가면 핸들을 바로잡으세요. 게이지가 가득 차면 부스터가 하나 생겨요. 직선에서 Ctrl로 쓰세요."],
  "手机客户端": ["On a phone", "휴대폰 클라이언트"],
  "自动加油，左手转向，右手漂移和喷射。手指可以从一个键直接滑到另一个键。": [
    "The kart accelerates by itself. Steer with your left hand, drift and boost with your right. You can slide a finger straight from one button to another.",
    "가속은 자동이에요. 왼손으로 방향을 잡고 오른손으로 드리프트와 부스터를 쓰세요. 손가락을 떼지 않고 다른 버튼으로 미끄러뜨려도 돼요."],

  // the questions
  "要注册吗？": ["Do I need an account?", "가입해야 하나요?"],
  "要。第一次打开时填账号名、昵称和密码，之后网页版和客户端都用这个账号。没有游客模式。": [
    "Yes. The first time, you choose an account name, a nickname and a password. That account then works in the web version and in the clients. There is no guest mode.",
    "네. 처음 열 때 계정 이름, 닉네임, 비밀번호를 입력하면 이후 웹 버전과 클라이언트에서 모두 그 계정을 써요. 게스트 모드는 없어요."],
  "网页版和客户端能一起玩吗？": ["Can web and client players race together?", "웹 버전과 클라이언트가 함께 플레이할 수 있나요?"],
  "能。两边用同一个账号，连同一个服务器，可以进同一个房间比赛。": [
    "Yes. Both use the same accounts and the same server, so you can race in the same room.",
    "네. 같은 계정으로 같은 서버에 접속하니 같은 방에서 경주할 수 있어요."],
  "客户端比网页版少什么？": ["What do the clients lack?", "클라이언트에는 없는 기능이 있나요?"],
  "俱乐部赛、AI 榜和地图工坊目前只有网页版有。网页版可以切换中文、英文和韩文，客户端现在只有中文。": [
    "Club races, the AI leaderboard and the map workshop are only in the web version for now. The web version can be switched between Chinese, English and Korean; the clients are only in Chinese so far.",
    "클럽전, AI 랭킹, 맵 제작소는 아직 웹 버전에만 있어요. 웹 버전은 중국어, 영어, 한국어로 바꿀 수 있지만 클라이언트는 지금 중국어만 지원해요."],
  "客户端要占多大地方？": ["How much space does the client take?", "클라이언트 용량은 얼마나 되나요?"],
  "用到什么下载什么。全部赛道、车和角色都下载下来大约 6 GB。": [
    "It downloads only what you use. All tracks, karts and characters together are about 6 GB.",
    "쓰는 것만 내려받아요. 트랙, 카트, 캐릭터를 모두 받으면 약 6 GB예요."],
  "Intel 芯片的 Mac 能用客户端吗？": ["Does the client run on an Intel Mac?", "Intel Mac에서도 클라이언트를 쓸 수 있나요?"],
  "不能，目前的客户端只支持 Apple 芯片。用网页版就行。": [
    "No, the client needs Apple silicon for now. The web version works.",
    "아니요, 지금은 Apple Silicon만 지원해요. 웹 버전을 이용하세요."],
  "这是官方的跑跑卡丁车吗？": ["Is this the official KartRider?", "공식 카트라이더인가요?"],
  "不是。KartSim 是爱好者做的非官方项目，和 Nexon 没有关系，也没有得到它的授权或认可。": [
    "No. KartSim is an unofficial project made by fans. It has no connection to Nexon and is neither licensed nor endorsed by it.",
    "아니요. KartSim은 팬이 만든 비공식 프로젝트예요. 넥슨과 관계가 없으며, 넥슨의 허가나 승인을 받지 않았어요."],
  "遇到问题去哪里说？": ["Where do I report a problem?", "문제가 생기면 어디에 알리나요?"],
  "到": ["Ask in the ", ""],
  "Telegram 群": ["Telegram group", "Telegram 그룹"],
  "里问，或者在": [" or open an issue on ", "에 물어보거나 "],
  "上提交。说清楚用的是网页版还是哪个客户端，会快很多。": [
    ". It goes much faster if you say whether you use the web version or which client.",
    "에 올려 주세요. 웹 버전인지, 어떤 클라이언트인지 적어 주시면 훨씬 빨리 해결돼요."],

  // the foot
  "回到顶部": ["Back to top", "맨 위로"],
  "相关链接": ["Links", "관련 링크"],
  "地图工坊": ["Map workshop", "맵 제작소"],
  "GitHub 源码": ["Source on GitHub", "GitHub 소스 코드"],
  "KartSim 是非官方的爱好者项目，与 Nexon 无关。游戏资源的版权属于原权利人。本页的画面都截自 KartSim 客户端。": [
    "KartSim is an unofficial fan project and is not connected to Nexon. The rights to the game's assets belong to their owners. All pictures on this page were taken in the KartSim client.",
    "KartSim은 비공식 팬 프로젝트이며 넥슨과 관계가 없어요. 게임 리소스의 저작권은 원저작권자에게 있어요. 이 페이지의 화면은 모두 KartSim 클라이언트에서 찍었어요."],

  // who is there
  "现在有 {count} 人在线": ["{count} online now", "지금 {count}명 접속 중"],
  "服务器开着，等你来开第一局": ["The server is up. Come and start the first race", "서버가 열려 있어요. 첫 경주를 시작해 보세요"],
};
