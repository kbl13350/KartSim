import { taiwanVehicles } from "../../resources/taiwan-vehicles";
import { taiwanVehicleVariants } from "../../resources/taiwan-vehicle-variants";

type Names = readonly [string, string];

/** Complete display-name catalog from CN item.kml; original Korean names retained where the resource meaning matches. */
const translations: Record<string, Names> = {
  "荷鲁斯之眼护目镜": ["Eye of Horus Goggles", "호루스의 눈 고글"],
  "闪亮迷你星星护目镜": ["Sparkling Mini Star Goggles", "반짝 미니 별 고글"],
  "美宝智能护目镜": ["Meibao Smart Goggles", "메이바오 스마트 고글"],
  "红羊护目镜": ["Red Sheep Goggles", "붉은 양 고글"],
  "熔岩 迅气球": ["Lava Xun Balloon", "용암 Xun 풍선"],
  "皮蛋木乃伊气球": ["Mummy Dao Balloon", "미라 다오 풍선"],
  "黑妞木乃伊气球": ["Mummy Dizni Balloon", "미라 디지니 풍선"],
  "水晶水瓶座气球": ["Crystal Aquarius Balloon", "크리스탈 물병자리 풍선"],
  "水晶双鱼座气球": ["Crystal Pisces Balloon", "크리스탈 물고기자리 풍선"],
  "水晶白羊座气球": ["Crystal Aries Balloon", "크리스탈 양자리 풍선"],
  "水晶金牛座气球": ["Crystal Taurus Balloon", "크리스탈 황소자리 풍선"],
  "水晶双子座气球": ["Crystal Gemini Balloon", "크리스탈 쌍둥이자리 풍선"],
  "水晶巨蟹座气球": ["Crystal Cancer Balloon", "크리스탈 게자리 풍선"],
  "水晶狮子座气球": ["Crystal Leo Balloon", "크리스탈 사자자리 풍선"],
  "水晶处女座气球": ["Crystal Virgo Balloon", "크리스탈 처녀자리 풍선"],
  "水晶天秤座气球": ["Crystal Libra Balloon", "크리스탈 천칭자리 풍선"],
  "水晶天蝎座气球": ["Crystal Scorpio Balloon", "크리스탈 전갈자리 풍선"],
  "水晶射手座气球": ["Crystal Sagittarius Balloon", "크리스탈 사수자리 풍선"],
  "水晶摩羯座气球": ["Crystal Capricorn Balloon", "크리스탈 염소자리 풍선"],
  "ZEEHO极核“防护盾”气球": ["ZEEHO Shield Balloon", "ZEEHO 실드 풍선"],
  "皇家星星牛奶盒气球": ["Royal Star Milk Carton Balloon", "로열 스타 우유팩 풍선"],
  "熊猫主题气球": ["Panda Theme Balloon", "판다 테마 풍선"],
  "美宝气球": ["Meibao Balloon", "메이바오 풍선"],
  "跑宝气球": ["Paobao Balloon", "파오바오 풍선"],
  "红羊气球": ["Red Sheep Balloon", "붉은 양 풍선"],
  "黄金驯鹿气球": ["Golden Reindeer Balloon", "황금 순록 풍선"],
  "筱气球": ["Shao Balloon", "샤오 풍선"],
  "威气球": ["Wei Balloon", "웨이 풍선"],
  "龟壳头饰": ["Turtle Shell Headgear", "거북 등껍질 머리장식"],
  "鲸鱼玩具头饰": ["Toy Whale Headgear", "고래 장난감 머리장식"],
  "宝宝俑头饰": ["Terracotta Bazzi Headgear", "배찌 병마용 머리장식"],
  "冬夜企鹅头饰": ["Winter Night Penguin Headgear", "겨울밤 펭귄 머리장식"],
  "朵朵紫花头饰": ["Purple Blossoms Headgear", "보랏빛 꽃 머리장식"],
  "茁壮嫩芽头饰": ["Growing Sprout Headgear", "무럭무럭 새싹 머리장식"],
  "芽芽头饰": ["Little Sprout Headgear", "새싹 머리장식"],
  "宝宝向日葵头饰": ["Bazzi Sunflower Headgear", "배찌 해바라기 머리장식"],
  "迷你盆栽头饰": ["Mini Plant Headgear", "미니 화분 머리장식"],
  "2027头饰": ["2027 Headgear", "2027 머리장식"],
  "熊猫耳机头饰": ["Panda Headphones", "판다 헤드폰"],
  "卡诺匹斯手杖": ["Canopus Wand", "카노푸스 핸드봉"],
  "珍爱小熊玩偶手杖": ["Beloved Teddy Wand", "소중한 곰인형 핸드봉"],
  "能量扳手手杖": ["Power Wrench Wand", "에너지 렌치 핸드봉"],
  "BB手杖": ["BB Wand", "BB 핸드봉"],
  "皮蛋木乃伊装": ["Mummy Dao Outfit", "다오 미라 코스튬"],
  "黑妞木乃伊装": ["Mummy Dizni Outfit", "디지니 미라 코스튬"],
  "婴儿宝宝奶萌熊装": ["Baby Bazzi Milk Bear Outfit", "아기 배찌 밀크베어 코스튬"],
  "伊丽莎白圣诞装": ["Elizabeth Christmas Outfit", "엘리자베스 크리스마스 코스튬"],
  "蕾蕾圣诞装": ["Reto Christmas Outfit", "레토 크리스마스 코스튬"],
  "迷你泰蒂": ["Mini Teti", "미니 테티"],
  "迷你BB机器人": ["Mini BB Robot", "미니 BB 로봇"],
  "迷你红羊": ["Mini Red Sheep", "미니 붉은 양"],
  "[赠送]光明骑士幸运宝石": ["[Gift] Light Knight Lucky Gem", "[선물] 빛의 기사 행운의 보석"],
  "金字塔封印结晶": ["Pyramid Seal Crystal", "피라미드 봉인 결정"],
  "迅 加速器特效箱": ["Xun Booster Effect Box", "Xun 부스터 이펙트 상자"],
  "皇家星星牛奶盒": ["Royal Star Milk Carton", "로열 스타 우유팩"],
  "圣诞礼物包裹": ["Christmas Parcel", "크리스마스 선물 꾸러미"],
  "稀有重聚箱": ["Rare Reunion Box", "레어 재회 상자"],
  "繁荣山丘锦鲤大礼包": ["Boomhill Lucky Bundle", "붐힐 행운의 패키지"],
  "阿努比斯之息炫光": ["Breath of Anubis Aura", "아누비스의 숨결 오라"],
  "星辰炫光": ["Stellar Aura", "스텔라 오라"],
  "无人机蜜蜂炫光": ["Drone Bee Aura", "드론비 오라"],
  "黄金沙痕印迹": ["Golden Sands Trail", "황금 모래 자국"],
  "熊猫脸印迹": ["Panda Face Trail", "판다 얼굴 자국"],
  "熊猫村小屋背景": ["Panda Village Room", "판다 마을 마이룸"],
  "耀竹城小屋背景": ["Yaozhu City Room", "야오주 시티 마이룸"],
  "卡诺匹斯碎片": ["Canopus Fragment", "카노푸스 조각"],
  "断裂齿轮": ["Broken Gear", "부서진 톱니바퀴"],
  "夸夸印章": ["Praise Stamp", "칭찬 도장"],
  "流体BB核心": ["Fluid BB Core", "유체 BB 코어"],
  "红羊暖心印章": ["Warm Red Sheep Stamp", "따뜻한 붉은 양 도장"],
  "迅 稀有道具车辆兑换券": ["Xun Rare Item Kart Voucher", "Xun 레어 아이템 카트 교환권"],
  "迅 稀有竞速车辆兑换券": ["Xun Rare Speed Kart Voucher", "Xun 레어 스피드 카트 교환권"],
  "飞行1111": ["Flying 1111", "플라잉 1111"],
  "飞行蜜蜂无人机": ["Flying Drone Bee", "플라잉 드론비"],
  "熊猫鼠鱼": ["Panda Cory", "판다 코리도라스"],
  "道具等级赛神话车手栏背景": ["Item Ranked Mythic Rider Frame", "아이템 등급전 신화 슬롯 배경"],
  "道具等级赛传说车手栏背景": ["Item Ranked Legendary Rider Frame", "아이템 등급전 전설 슬롯 배경"],
  "道具等级赛英雄车手栏背景": ["Item Ranked Heroic Rider Frame", "아이템 등급전 영웅 슬롯 배경"],
  "道具等级赛精锐车手栏背景": ["Item Ranked Elite Rider Frame", "아이템 등급전 정예 슬롯 배경"],
  "道具等级赛荣誉车手栏背景": ["Item Ranked Honor Rider Frame", "아이템 등급전 명예 슬롯 배경"],
  "竞速等级赛神话车手栏背景": ["Speed Ranked Mythic Rider Frame", "스피드 등급전 신화 슬롯 배경"],
  "竞速等级赛传说车手栏背景": ["Speed Ranked Legendary Rider Frame", "스피드 등급전 전설 슬롯 배경"],
  "竞速等级赛英雄车手栏背景": ["Speed Ranked Heroic Rider Frame", "스피드 등급전 영웅 슬롯 배경"],
  "竞速等级赛精锐车手栏背景": ["Speed Ranked Elite Rider Frame", "스피드 등급전 정예 슬롯 배경"],
  "竞速等级赛荣誉车手栏背景": ["Speed Ranked Honor Rider Frame", "스피드 등급전 명예 슬롯 배경"],
  "迅 阿努比斯之息加速器特效": ["Xun Breath of Anubis Booster", "Xun 아누비스의 숨결 부스터"],
  "迅 鎏金漫舞加速器特效": ["Xun Golden Waltz Booster", "Xun 황금빛 춤 부스터"],
  "竹林之息加速器特效": ["Bamboo Breeze Booster", "대나무 숲의 숨결 부스터"],
  "威": ["Wei", "웨이"],
  "筱": ["Shao", "샤오"],
  "美宝": ["Meibao", "메이바오"],
  "跑宝": ["Paobao", "파오바오"],
  "+50%经验卡": [
    "+50% experience card",
    "+50% 경험치 카드"
  ],
  "+50%金币卡": [
    "+50% Lucci Card",
    "+50%루찌카드"
  ],
  "1000幸运币卡": [
    "1000 Lucky Coin Card",
    "1000행운 동전카드"
  ],
  "100T大锤": [
    "100T Sledgehammer",
    "100T 큰 망치"
  ],
  "100万金币卡": [
    "1 million Lucci card",
    "100만 루찌 카드"
  ],
  "100天情侣对戒": [
    "100-day couple ring",
    "100일 커플링"
  ],
  "100天纪念气球": [
    "100 Days Commemorative Balloon",
    "100일 기념 풍선"
  ],
  "100幸运币卡": [
    "100 Lucky Coin Card",
    "100행운 동전카드"
  ],
  "10万金币卡": [
    "100,000 Lucci Card",
    "100,000루찌카드"
  ],
  "10周年头饰": [
    "10th Anniversary Headband",
    "10주년 머리띠"
  ],
  "10周年手杖": [
    "10th Anniversary Cane",
    "10주년 지팡이"
  ],
  "10周年气球": [
    "10th Anniversary Balloon",
    "10주년 풍선"
  ],
  "10周年生日蛋糕": [
    "10th Anniversary Birthday Cake",
    "10주년 생일 케이크"
  ],
  "10周年纪念右宝石": [
    "10th Anniversary Right Gemstone",
    "10주년 기념 오른쪽 원석"
  ],
  "10周年纪念宝宝": [
    "10th Anniversary Bazzi",
    "10주년배찌"
  ],
  "10周年纪念宝石": [
    "10th Anniversary Gemstone",
    "10주년 기념 보석"
  ],
  "10周年纪念左宝石": [
    "10th Anniversary Left Gemstone",
    "10주년 왼쪽 원석"
  ],
  "10周年纪念黄金宝宝": [
    "10th Anniversary Gold Bazzi",
    "10주년 골드배찌"
  ],
  "10周年超幸运宝石": [
    "10th Anniversary Super Lucky Gem",
    "10주년 슈퍼 럭키 젬"
  ],
  "10周年车牌": [
    "10th Anniversary License Plate",
    "10주년 번호판"
  ],
  "1111 SVIP通行证手杖": [
    "1111 SVIP Pass Cane",
    "1111 SVIP 패스 지팡이"
  ],
  "1111头饰": [
    "1111 Headband",
    "1111 머리띠"
  ],
  "1111宝石": [
    "1111 gems",
    "1111 보석"
  ],
  "11周年头饰": [
    "11th Anniversary Headband",
    "11주년 머리띠"
  ],
  "11周年宠物": [
    "11th Anniversary Pet",
    "11주년 기념 애완동물"
  ],
  "11周年手杖": [
    "11th Anniversary Cane",
    "11주년 지팡이"
  ],
  "11周年气球": [
    "11th Anniversary Balloon",
    "11주년 풍선"
  ],
  "11周年礼盒": [
    "11th Anniversary Gift Box",
    "11주년 선물상자"
  ],
  "11周年福福购物袋": [
    "11th Anniversary Fufu Shopping Bag",
    "11주년 후푸 쇼핑백"
  ],
  "12周年头饰": [
    "12th Anniversary Headband",
    "12주년 머리띠"
  ],
  "12周年幸运印章": [
    "12th Anniversary Lucky Stamp",
    "12주년 럭키 스탬프"
  ],
  "12周年幸运礼盒": [
    "12th Anniversary Lucky Gift Box",
    "12주년 행운선물상자"
  ],
  "12周年手杖": [
    "12th Anniversary Cane",
    "12주년 지팡이"
  ],
  "12周年气球": [
    "12th Anniversary Balloon",
    "12주년 풍선"
  ],
  "12周年炫光": [
    "12th Anniversary Aura",
    "12주년 오라"
  ],
  "12周年生日蛋糕": [
    "12th Anniversary Birthday Cake",
    "12주년 생일 케이크"
  ],
  "13周年头饰": [
    "13th Anniversary Headband",
    "13주년 머리띠"
  ],
  "13周年手杖": [
    "13th Anniversary Cane",
    "13주년 지팡이"
  ],
  "13周年气球": [
    "13th Anniversary Balloon",
    "13주년 풍선"
  ],
  "13周年黄金箱": [
    "13th Anniversary Gold Box",
    "13주년 골드박스"
  ],
  "14周年宝石": [
    "14th Anniversary Gemstone",
    "14주년 기념 원석"
  ],
  "14周年庆典摩托 9": [
    "14th Anniversary Celebration Motorcycle 9",
    "14주년 기념 오토바이 9"
  ],
  "14周年炫光": [
    "14th Anniversary Aura",
    "14주년 오라"
  ],
  "14周年纪念超人尼欧": [
    "14th Anniversary Superman Neo",
    "14주년 슈퍼맨 네오"
  ],
  "14周年飞行宠物": [
    "14th Anniversary Flying Pet",
    "14주년 플라잉펫"
  ],
  "14周年黄金齿轮": [
    "14th Anniversary Golden Gear",
    "14주년 골든 기어"
  ],
  "15周年宝石": [
    "15th Anniversary Gemstone",
    "15주년 기념 보석"
  ],
  "15周年气球": [
    "15th Anniversary Balloon",
    "15주년 풍선"
  ],
  "15周年纪念头饰": [
    "15th Anniversary Headband",
    "15주년 머리띠"
  ],
  "15周年纪念箱": [
    "15th Anniversary Box",
    "15주년 기념 상자"
  ],
  "15周年迷你宝宝宠物": [
    "15th Anniversary Mini Bazzi Pet",
    "15주년 미니 배찌 펫"
  ],
  "16周年宝石": [
    "16th Anniversary Gemstone",
    "16주년 기념 보석"
  ],
  "16周年手杖": [
    "16th Anniversary Cane",
    "16주년 지팡이"
  ],
  "16周年气球": [
    "16th Anniversary Balloon",
    "16주년 풍선"
  ],
  "16周年蓝蓝": [
    "16th Anniversary Marid",
    "16주년 마리드"
  ],
  "16周年飞宠": [
    "16th Anniversary Flying Pet",
    "16주년 플라잉펫"
  ],
  "16周年黄金齿轮": [
    "16th Anniversary Golden Gear",
    "16주년 골든 기어"
  ],
  "17周年倒计时盒": [
    "17th Anniversary Countdown Box",
    "17주년 카운트다운 상자"
  ],
  "17周年宝石": [
    "17th Anniversary Gemstone",
    "17주년 기념 보석"
  ],
  "17周年礼盒": [
    "17th Anniversary Gift Box",
    "17주년 선물상자"
  ],
  "18周年宝石": [
    "18th Anniversary Gemstone",
    "18주년 기념 원석"
  ],
  "19周年反光球": [
    "19th Anniversary Reflective Ball",
    "19주년 반사구"
  ],
  "19周年反光球手杖": [
    "19th Anniversary Reflective Ball Cane",
    "19주년 반사볼 지팡이"
  ],
  "19周年车牌": [
    "19th Anniversary License Plate",
    "19주년 번호판"
  ],
  "1万金币卡": [
    "10,000 Lucci Card",
    "10,000루찌카드"
  ],
  "1千金币卡": [
    "1,000 Lucci Card",
    "1,000루찌카드"
  ],
  "1号球": [
    "Ball 1",
    "공 1"
  ],
  "1星龙珠": [
    "1 Star Dragon Ball",
    "1 스타 드래곤볼"
  ],
  "1星龙珠（青）": [
    "1 Star Dragon Ball (Blue)",
    "1 스타 드래곤볼(파란색)"
  ],
  "2009日出车牌": [
    "2009 Sunrise license plate",
    "2009 선라이즈 번호판"
  ],
  "2009星光头饰": [
    "2009 Starlight Headband",
    "2009별빛 머리띠"
  ],
  "2009曙光气球": [
    "2009 Dawn Balloon",
    "2009 새벽 풍선"
  ],
  "2009辉煌手杖": [
    "2009 Brilliant Cane",
    "2009화려한 지팡이"
  ],
  "200天情侣对戒": [
    "200 days couple ring",
    "200일 커플링"
  ],
  "200天纪念气球": [
    "200 Days Commemorative Balloon",
    "200일 기념 풍선"
  ],
  "2010曙光太阳镜": [
    "2010 Dawn Sunglasses",
    "2010 던 선글라스"
  ],
  "2010曙光头饰": [
    "2010 Dawn Headband",
    "2010 새벽 머리띠"
  ],
  "2010曙光手杖": [
    "2010 Dawn Cane",
    "2010 새벽 지팡이"
  ],
  "2010曙光气球": [
    "2010 Dawn Balloon",
    "2010 새벽 풍선"
  ],
  "2011头饰": [
    "2011 Headband",
    "2011 머리띠"
  ],
  "2011手杖": [
    "2011 Cane",
    "2011 지팡이"
  ],
  "2011气球": [
    "2011 Balloon",
    "2011 풍선"
  ],
  "2011车牌": [
    "2011 license plate",
    "2011년 번호판"
  ],
  "2012万圣节小屋": [
    "2012 Halloween Cabin",
    "2012 할로윈 캐빈"
  ],
  "2012头饰": [
    "2012 Headband",
    "2012 머리띠"
  ],
  "2012手杖": [
    "2012 Cane",
    "2012 지팡이"
  ],
  "2012护目镜": [
    "2012 Goggles",
    "2012 고글"
  ],
  "2012气球": [
    "2012 Balloon",
    "2012 풍선"
  ],
  "2012车牌": [
    "2012 license plate",
    "2012년 번호판"
  ],
  "2013头饰": [
    "2013 Headband",
    "2013 머리띠"
  ],
  "2013手杖": [
    "2013 Cane",
    "2013 지팡이"
  ],
  "2013护目镜": [
    "2013 Goggles",
    "2013 고글"
  ],
  "2013气球": [
    "2013 Balloon",
    "2013 풍선"
  ],
  "2015咩咩头饰": [
    "2015 Baa Baa Headband",
    "2015 양 머리띠"
  ],
  "2015咩咩手杖": [
    "2015 Baa Baa Cane",
    "2015 양 지팡이"
  ],
  "2015咩咩气球": [
    "2015 Baa Baa Balloon",
    "2015 양 풍선"
  ],
  "2015咩咩车牌": [
    "2015 Baa Baa Plate",
    "2015 양 번호판"
  ],
  "2016 端午节粽子": [
    "2016 Dragon Boat Festival Zongzi",
    "2016 용선축제 종즈"
  ],
  "2016 豪华红包": [
    "2016 Luxury Red Envelope",
    "2016 럭셔리 빨간 봉투"
  ],
  "2016头饰": [
    "2016 Headband",
    "2016 머리띠"
  ],
  "2016手杖": [
    "2016 Cane",
    "2016 지팡이"
  ],
  "2016气球": [
    "2016 Balloon",
    "2016 풍선"
  ],
  "2016福袋": [
    "2016 Lucky Bag",
    "2016 복주머니"
  ],
  "2017 光棍节齿轮": [
    "2017 Singles Day Gear",
    "2017 광군제 기어"
  ],
  "2017 光棍节齿轮气球": [
    "2017 Singles Day Gear Balloon",
    "2017 광군제 기어 풍선"
  ],
  "2017 幸运粽线": [
    "2017 Lucky Rice Dumpling Line",
    "2017 행운쌀만두 라인"
  ],
  "2017 粽子": [
    "2017 Zongzi",
    "2017 종즈"
  ],
  "2017万圣节骷髅礼盒": [
    "2017 Halloween Skeleton Gift Box",
    "2017 할로윈 해골 선물 상자"
  ],
  "2017万圣节骷髅糖": [
    "2017 Halloween Skull Candy",
    "2017 할로윈 해골 사탕"
  ],
  "2017幸运石板宝石": [
    "2017 Lucky Slate Gemstone",
    "2017 행운의 슬레이트 원석"
  ],
  "2017粉色齿轮": [
    "2017 Pink Gear",
    "2017 핑크기어"
  ],
  "2017骷髅气球": [
    "2017 Skeleton Balloon",
    "2017스켈레톤 풍선"
  ],
  "2018 回馈礼盒": [
    "2018 Feedback Gift Box",
    "2018 피드백 선물 상자"
  ],
  "2018“乐”之宝石": [
    "2018 Joy Gem",
    "2018 기쁨 보석"
  ],
  "2018“年”之宝石": [
    "2018 “Year” Gemstone",
    "2018 “연도” 원석"
  ],
  "2018“快”之宝石": [
    "2018 \"Quick\" Gem",
    "2018 \"빠른\" 보석"
  ],
  "2018“新”之宝石": [
    "2018 “New” Gem",
    "2018 “새로운” 보석"
  ],
  "2018新春红包": [
    "2018 New Year Red Envelope",
    "2018 새해 빨간 봉투"
  ],
  "2018柴犬宝石": [
    "2018 Shiba Inu Gem",
    "2018 시바견 보석"
  ],
  "2019 万圣节箱": [
    "2019 Halloween Box",
    "2019 할로윈 상자"
  ],
  "2019 幸运粽线": [
    "2019 Lucky Rice Dumpling Line",
    "2019 행운쌀만두 라인"
  ],
  "2019 端午粽子": [
    "2019 Dragon Boat Festival Zongzi",
    "2019 용선축제 종즈"
  ],
  "2021 KCL新世代 V1": [
    "2021 KCL New Generation V1",
    "2021 KCL 뉴제너레이션 V1"
  ],
  "2021 KCL新世代 V1 典藏版": [
    "2021 KCL New Generation V1 Collector’s Edition",
    "2021 KCL New Generation V1 컬렉터즈 에디션"
  ],
  "2021头饰": [
    "2021 Headband",
    "2021 머리띠"
  ],
  "2021宠物齿轮": [
    "2021 Pet Gear",
    "2021 애완동물 기어"
  ],
  "2021小屋背景齿轮": [
    "2021 Room Background Gear",
    "2021마이룸 배경기어"
  ],
  "2021手杖": [
    "2021 Cane",
    "2021 지팡이"
  ],
  "2021气球": [
    "2021 Balloon",
    "2021 풍선"
  ],
  "2021角色齿轮": [
    "2021 Character Gear",
    "2021 캐릭터 기어"
  ],
  "2021飞行宠物齿轮": [
    "2021 Flying Pet Gear",
    "2021 플라잉 펫 기어"
  ],
  "2022 V1装饰齿轮": [
    "2022 V1 Decoration Gear",
    "2022 V1 데코레이션 기어"
  ],
  "2022 粽子": [
    "2022 Zongzi",
    "2022 종즈"
  ],
  "2022宝宝角色自选券": [
    "2022 Bazzi Character Voucher",
    "2022배찌캐릭터 상품권"
  ],
  "2022宠物齿轮": [
    "2022 Pet Gear",
    "2022애완동물 기어"
  ],
  "2022小屋背景齿轮": [
    "2022 Room Background Gear",
    "2022마이룸 배경기어"
  ],
  "2022护目镜": [
    "2022 Goggles",
    "2022 고글"
  ],
  "2022皮蛋角色自选券": [
    "2022 Dao Character Selection Voucher",
    "2022 다오 캐릭터 선택권"
  ],
  "2022装饰道具齿轮": [
    "2022 Decoration Props Gear",
    "2022 장식 소품 기어"
  ],
  "2022角色服饰自选券": [
    "2022 Character Costume Voucher",
    "2022 캐릭터 의상 이용권"
  ],
  "2022角色齿轮": [
    "2022 Character Gear",
    "2022 캐릭터 기어"
  ],
  "2022飞行宠物齿轮": [
    "2022 Flying Pet Gear",
    "2022 플라잉 펫 기어"
  ],
  "2022黑妞角色自选券": [
    "2022 Dizni Character Voucher",
    "2022디지니캐릭터 이용권"
  ],
  "2023圣诞礼盒": [
    "2023 Christmas Gift Box",
    "2023 크리스마스 선물 상자"
  ],
  "2023小屋背景齿轮": [
    "2023 Room Background Gear",
    "2023마이룸 배경기어"
  ],
  "2023巧克力": [
    "2023 Chocolate",
    "2023초콜릿"
  ],
  "2023巧克力盒": [
    "2023 Chocolate Box",
    "2023 초콜릿 상자"
  ],
  "2023巧克力蝴蝶结": [
    "2023 Chocolate Bow",
    "2023 초콜릿 리본"
  ],
  "2023清明节齿轮": [
    "2023 Qingming Festival Gear",
    "2023 청명절 기어"
  ],
  "2023粽子": [
    "2023 Zongzi",
    "2023종즈"
  ],
  "2023红包": [
    "2023 red envelope",
    "2023 빨간 봉투"
  ],
  "2024头饰": [
    "2024 Headband",
    "2024 머리띠"
  ],
  "2024小屋背景齿轮": [
    "2024 Room Background Gear",
    "2024마이룸 배경기어"
  ],
  "2024红包": [
    "2024 red envelope",
    "2024 빨간 봉투"
  ],
  "2025头饰": [
    "2025 Headband",
    "2025 머리띠"
  ],
  "2025红包": [
    "2025 red envelope",
    "2025 빨간 봉투"
  ],
  "2026 欢乐聚享装": [
    "2026 Happy Party Outfit",
    "2026 해피 파티 의상"
  ],
  "2026国庆气球": [
    "2026 National Day Balloon",
    "2026 국경일 풍선"
  ],
  "2026红包": [
    "2026 red envelope",
    "2026 빨간 봉투"
  ],
  "20周年头饰": [
    "20th Anniversary Headband",
    "20주년 머리띠"
  ],
  "20周年宝石": [
    "20th Anniversary Gemstone",
    "20주년 기념 원석"
  ],
  "20周年手杖": [
    "20th Anniversary Cane",
    "20주년 지팡이"
  ],
  "20周年时光车手栏背景": [
    "20th Anniversary Rider Slot Background",
    "20주년 기념 축하 배경"
  ],
  "20周年棉花糖 迅": [
    "20th Anniversary Cotton XUN",
    "20주년 코튼 XUN"
  ],
  "20周年气球": [
    "20th Anniversary Balloon",
    "20주년 풍선"
  ],
  "20周年炫光": [
    "20th Anniversary Aura",
    "20주년 오라"
  ],
  "20周年特殊箱": [
    "20th Anniversary Special Box",
    "20주년 스페셜 박스"
  ],
  "20周年蛋糕": [
    "20th Anniversary Cake",
    "20주년 케이크"
  ],
  "20周年车手栏背景": [
    "20th Anniversary Rider Slot Background",
    "20주년 라이더 눕 배경"
  ],
  "20周年车牌": [
    "20th Anniversary License Plate",
    "20주년 번호판"
  ],
  "20周年黄金宝宝": [
    "20th Anniversary Gold Bazzi",
    "20주년 기념 골드 배찌"
  ],
  "21号喷雾飞宠": [
    "No. 21 Spray Flying Pet",
    "21호 스프레이 플라잉펫"
  ],
  "21号喷雾飞宠-α": [
    "No. 21 Spray Flying Pet-α",
    "아니요. 21 스프레이 플라잉 펫-α"
  ],
  "2万金币卡": [
    "20,000 Lucci Card",
    "20,000루찌카드"
  ],
  "2千金币卡": [
    "2000 Lucci Card",
    "2000루찌카드"
  ],
  "2号球": [
    "Ball 2",
    "공 2"
  ],
  "2周年纪念气球": [
    "2nd Anniversary Balloon",
    "2주년 풍선"
  ],
  "2星龙珠": [
    "2 Star Dragon Ball",
    "2성 드래곤볼"
  ],
  "2星龙珠（青）": [
    "2 Star Dragon Ball (Blue)",
    "2성 드래곤볼(블루)"
  ],
  "3.6.9 车辆齿轮气球": [
    "3.6.9 Vehicle Gear Balloon",
    "3.6.9 차량장비 풍선"
  ],
  "3.6.9车辆齿轮": [
    "3.6.9 Vehicle Gear",
    "3.6.9 차량 기어"
  ],
  "300天情侣对戒": [
    "300 days couple ring",
    "300일 커플링"
  ],
  "300天纪念气球": [
    "300 Days Commemorative Balloon",
    "300일 기념 풍선"
  ],
  "300幸运币卡": [
    "300 Lucky Coin Card",
    "300행운 동전카드"
  ],
  "3万金币卡": [
    "30,000 Lucci Card",
    "30,000루찌카드"
  ],
  "3亿纪念气球": [
    "300 Million Commemorative Balloon",
    "3억 기념 풍선"
  ],
  "3千金币卡": [
    "3,000 Lucci Card",
    "3,000루찌카드"
  ],
  "3号球": [
    "Ball 3",
    "공 3"
  ],
  "3周年手杖": [
    "3rd Anniversary Cane",
    "3주년 지팡이"
  ],
  "3周年气球": [
    "3rd Anniversary Balloon",
    "3주년 풍선"
  ],
  "3周年车牌": [
    "3rd Anniversary License Plate",
    "3주년 기념 번호판"
  ],
  "3星龙珠": [
    "3 Star Dragon Ball",
    "3성 드래곤볼"
  ],
  "3星龙珠（青）": [
    "3 Star Dragon Ball (Blue)",
    "3성 드래곤볼(블루)"
  ],
  "4号球": [
    "Ball No. 4",
    "4번 공"
  ],
  "4周年头饰": [
    "4th Anniversary Headband",
    "4주년 머리띠"
  ],
  "4周年手杖": [
    "4th Anniversary Cane",
    "4주년 지팡이"
  ],
  "4周年气球": [
    "4th Anniversary Balloon",
    "4주년 풍선"
  ],
  "4周年车牌": [
    "4th Anniversary License Plate",
    "4주년 번호판"
  ],
  "4星龙珠": [
    "4 Star Dragon Ball",
    "4성 드래곤볼"
  ],
  "4星龙珠（青）": [
    "4 Star Dragon Ball (Blue)",
    "4성 드래곤볼(블루)"
  ],
  "5.1车牌": [
    "5.1 license plate",
    "5.1 번호판"
  ],
  "500万金币卡": [
    "5 million Lucci card",
    "5백만 루찌 카드"
  ],
  "500年蛟龙": [
    "500-year-old dragon",
    "500세 용"
  ],
  "500幸运币卡": [
    "500 Lucky Coin Card",
    "500행운 동전카드"
  ],
  "50万金币卡": [
    "500,000 Lucci Card",
    "500,000루찌카드"
  ],
  "50天情侣对戒": [
    "50-day couple ring",
    "50일 커플링"
  ],
  "50天纪念气球": [
    "50 Days Commemorative Balloon",
    "50일 기념 풍선"
  ],
  "50幸运币卡": [
    "50 Lucky Coin Card",
    "50행운 동전카드"
  ],
  "51头饰": [
    "51 Headband",
    "51 머리띠"
  ],
  "520气球": [
    "520 Balloon",
    "520 풍선"
  ],
  "5万金币卡": [
    "50,000 Lucci Card",
    "50,000루찌카드"
  ],
  "5千金币卡": [
    "5000 Lucci Card",
    "5,000루찌카드"
  ],
  "5号球": [
    "Ball No. 5",
    "5번 공"
  ],
  "5周年纪念头饰": [
    "5th Anniversary Headband",
    "5주년 머리띠"
  ],
  "5周年纪念手杖": [
    "5th Anniversary Cane",
    "5주년 기념 지팡이"
  ],
  "5周年纪念气球": [
    "5th Anniversary Balloon",
    "5주년 풍선"
  ],
  "5周年纪念车牌": [
    "5th Anniversary License Plate",
    "5주년 번호판"
  ],
  "5星龙珠": [
    "5 Star Dragon Ball",
    "5성 드래곤볼"
  ],
  "5星龙珠（青）": [
    "5 Star Dragon Ball (Blue)",
    "5성 드래곤볼(블루)"
  ],
  "6号球": [
    "Ball 6",
    "공 6"
  ],
  "6周年纪念头饰": [
    "6th Anniversary Headband",
    "6주년 머리띠"
  ],
  "6周年纪念护目镜": [
    "6th Anniversary Goggles",
    "6주년 고글"
  ],
  "6周年纪念气球": [
    "6th Anniversary Balloon",
    "6주년 풍선"
  ],
  "6星龙珠": [
    "6 Star Dragon Ball",
    "6성 드래곤볼"
  ],
  "6星龙珠（青）": [
    "6 Star Dragon Ball (Blue)",
    "6성 드래곤볼(블루)"
  ],
  "7周年头饰": [
    "7th Anniversary Headband",
    "7주년 머리띠"
  ],
  "7周年手杖": [
    "7th Anniversary Cane",
    "7주년 지팡이"
  ],
  "7周年打折券": [
    "7th Anniversary Discount Coupon",
    "7주년 할인쿠폰"
  ],
  "7周年气球": [
    "7th Anniversary Balloon",
    "7주년 풍선"
  ],
  "7周年纪念礼盒": [
    "7th Anniversary Gift Box",
    "7주년 선물상자"
  ],
  "7周年车牌": [
    "7th Anniversary License Plate",
    "7주년 번호판"
  ],
  "7星龙珠": [
    "7 Star Dragon Ball",
    "7 스타 드래곤볼"
  ],
  "7星龙珠（青）": [
    "7 Star Dragon Ball (Blue)",
    "7 스타 드래곤볼(블루)"
  ],
  "888 9": [
    "888 9",
    "888 9"
  ],
  "888印迹": [
    "888 Skid Mark",
    "888스키드 마크"
  ],
  "888宠物": [
    "888 Pet",
    "888애완동물"
  ],
  "888小屋": [
    "888 Cabin",
    "888 캐빈"
  ],
  "888幸运印章": [
    "888 Lucky Seal",
    "888 행운의 인장"
  ],
  "888幸运礼盒": [
    "888 Lucky Gift Box",
    "888 행운의 선물 상자"
  ],
  "888幸运箱": [
    "888 Lucky Box",
    "888 럭키박스"
  ],
  "888福运气球": [
    "888 Fortune Balloon",
    "888 행운의 풍선"
  ],
  "888红色礼盒": [
    "888 red gift box",
    "888 빨간색 선물 상자"
  ],
  "888纯银神钟": [
    "888 sterling silver divine clock",
    "888 스털링 실버 신성한 시계"
  ],
  "888魔法箱": [
    "888 Magic Box",
    "888 매직박스"
  ],
  "8周年头饰": [
    "8th Anniversary Headband",
    "8주년 머리띠"
  ],
  "8周年气球": [
    "8th Anniversary Balloon",
    "8주년 풍선"
  ],
  "8周年车牌": [
    "8th Anniversary License Plate",
    "8주년 번호판"
  ],
  "9个能量兑换券": [
    "9 energy exchange coupons",
    "9 에너지 교환권"
  ],
  "9代 启动器": [
    "9th generation launcher",
    "9세대 런처"
  ],
  "9代启动器变形齿轮": [
    "9th generation starter deformation gear",
    "9세대 스타터 변형기어"
  ],
  "9周年头饰": [
    "9th Anniversary Headband",
    "9주년 머리띠"
  ],
  "9周年宠物": [
    "9th Anniversary Pet",
    "9주년 기념 애완동물"
  ],
  "9周年手杖": [
    "9th Anniversary Cane",
    "9주년 지팡이"
  ],
  "9周年手杖 한국": [
    "9th Anniversary Cane (Korea)",
    "9주년 지팡이 (한국)"
  ],
  "9周年时光胶囊": [
    "9th Anniversary Time Capsule",
    "9주년 타임캡슐"
  ],
  "9周年气球": [
    "9th Anniversary Balloon",
    "9주년 풍선"
  ],
  "9周年炫光": [
    "9th Anniversary Aura",
    "9주년 오라"
  ],
  "9周年纪念蛋糕": [
    "9th Anniversary Cake",
    "9주년 케이크"
  ],
  "9周年车牌": [
    "9th Anniversary License Plate",
    "9주년 번호판"
  ],
  "ACER INTEL SR": [
    "ACER INTEL SR",
    "ACER INTEL SR"
  ],
  "AI车辆礼盒": [
    "AI Vehicle Gift Box",
    "AI 차량 선물 상자"
  ],
  "ALL车辆齿轮": [
    "ALL Vehicle Gear",
    "모든 차량 기어"
  ],
  "Acer头饰": [
    "Acer Headband",
    "Acer 머리띠"
  ],
  "Acer气球": [
    "Acer Balloon",
    "에이서 풍선"
  ],
  "Acer车牌": [
    "Acer license plate",
    "Acer 번호판"
  ],
  "BB-9": [
    "BB-9",
    "BB-9"
  ],
  "BINGO幸运盒": [
    "BINGO Lucky Box",
    "BINGO 럭키박스"
  ],
  "BINGO幸运箱": [
    "BINGO Lucky Box",
    "BINGO 럭키박스"
  ],
  "BINGO数字变更券": [
    "BINGO Digital Change Voucher",
    "BINGO 디지털 교환권"
  ],
  "BINGO礼物替换券": [
    "BINGO Gift Replacement Coupon",
    "BINGO 선물교환권"
  ],
  "BINGO重置券": [
    "BINGO Reset Coupon",
    "BINGO 재설정 쿠폰"
  ],
  "Bingo数字变更卡": [
    "Bingo Number Change Card",
    "빙고 번호 변경 카드"
  ],
  "Bingo球兑换券": [
    "Bingo Ball Exchange Voucher",
    "빙고볼 교환권"
  ],
  "Bingo球头饰": [
    "Bingo Ball Headband",
    "빙고볼 머리띠"
  ],
  "Bingo球手杖": [
    "Bingo Ball Cane",
    "빙고볼 지팡이"
  ],
  "Bingo礼物盒": [
    "Bingo Gift Box",
    "빙고 선물 상자"
  ],
  "Bingo金卡": [
    "Bingo Gold Card",
    "빙고 골드 카드"
  ],
  "Bingo金质气球": [
    "Bingo Gold Balloon",
    "빙고 골드 풍선"
  ],
  "Bingo铜卡": [
    "Bingo Bronze Card",
    "빙고 브론즈 카드"
  ],
  "Bingo铜质气球": [
    "Bingo Copper Balloon",
    "빙고 구리 풍선"
  ],
  "Bingo银卡": [
    "Bingo Silver Card",
    "빙고 실버 카드"
  ],
  "Bingo银质气球": [
    "Bingo Silver Balloon",
    "빙고 실버 풍선"
  ],
  "Bug气球": [
    "Bug Balloon",
    "버그 풍선"
  ],
  "C4炸弹头饰": [
    "C4 Bomb Headband",
    "C4 폭탄 머리띠"
  ],
  "DJ少女": [
    "DJ Girl",
    "DJ 소녀"
  ],
  "DJ少女气球": [
    "DJ Girl Balloon",
    "DJ걸 풍선"
  ],
  "DJ护目镜": [
    "DJ Goggles",
    "DJ 고글"
  ],
  "DJ舞台 V1": [
    "DJ Stage V1",
    "DJ 스테이지 V1"
  ],
  "Duang宝宝": [
    "Duang Bazzi",
    "두앙배찌"
  ],
  "Duang宝石": [
    "Duang Gem",
    "두앙젬"
  ],
  "E2宝石": [
    "E2 Gem",
    "E2 보석"
  ],
  "E2气球": [
    "E2 Balloon",
    "E2 풍선"
  ],
  "F724 Z7+": [
    "F724 Z7+",
    "F724 Z7+"
  ],
  "Fabia晶锐PRO": [
    "Fabia PRO",
    "파비아 PRO"
  ],
  "Fabia晶锐喷漆": [
    "Fabia Paint",
    "FabiaJingrui 페인트"
  ],
  "Fabia晶锐染色剂": [
    "Fabia Jingrui Dye",
    "FabiaJingrui 염색약"
  ],
  "Fabia晶锐气球": [
    "Fabia Jingrui Balloon",
    "FabiaJingrui 풍선"
  ],
  "Fabia晶锐车牌": [
    "Fabia Jingrui license plate",
    "Fabia Jinrui 번호판"
  ],
  "Fishing_Gold": [
    "Fishing_Gold",
    "Fishing_Gold"
  ],
  "Fishing_Silver": [
    "Fishing_Silver",
    "Fishing_Silver"
  ],
  "G3700 GT Z7+": [
    "G3700 GT Z7+",
    "G3700 GT Z7+"
  ],
  "G3700 GT Z7+ 引擎": [
    "G3700 GT Z7+ Engine",
    "G3700 GT Z7+ 엔진"
  ],
  "G3700 GT Z7+ 车体": [
    "G3700 GT Z7+ body",
    "G3700 GT Z7+ 본체"
  ],
  "G3700 GT Z7+ 车灯": [
    "G3700 GT Z7+ headlight",
    "G3700 GT Z7+ 헤드라이트"
  ],
  "G3700 GT Z7+ 轮胎": [
    "G3700 GT Z7+ Tires",
    "G3700 GT Z7+ 타이어"
  ],
  "G3宝石": [
    "G3 Gem",
    "G3 보석"
  ],
  "G3气球": [
    "G3 Balloon",
    "G3 풍선"
  ],
  "GP王者山东省气球": [
    "GP King Shandong Province Balloon",
    "GP 산동성 왕 풍선"
  ],
  "GP赛金牌宝石": [
    "GP gold medal gem",
    "GP 금메달 보석"
  ],
  "GP赛铜牌宝石": [
    "GP Race Bronze Medal Gem",
    "GP 레이스 동메달 보석"
  ],
  "GP赛银牌宝石": [
    "GP Silver Medal Gem",
    "GP 은메달 보석"
  ],
  "GP赛门票": [
    "GP race tickets",
    "GP 경주 티켓"
  ],
  "Gstorm": [
    "Gstorm",
    "Gstorm"
  ],
  "Gstorm 头饰": [
    "Gstorm Headband",
    "Gstorm 머리띠"
  ],
  "Gstorm 气球": [
    "Gstorm Balloon",
    "Gstorm 풍선"
  ],
  "Gstorm 迅": [
    "Gstorm XUN",
    "Gstorm XUN"
  ],
  "G型改装部件": [
    "G type modification parts",
    "G형 개조 부품"
  ],
  "HT 宝石": [
    "HT Gem",
    "HT 보석"
  ],
  "HT 引擎卡片": [
    "HT Engine Card",
    "HT 엔진 카드"
  ],
  "HT+ 宝石": [
    "HT+ Gem",
    "HT+ 보석"
  ],
  "HT+ 引擎卡片": [
    "HT+ Engine Card",
    "HT+ 엔진 카드"
  ],
  "HT时代气球": [
    "HT Era Balloon",
    "HT 시대 풍선"
  ],
  "HelloKitty": [
    "Hello Kitty",
    "HelloKitty"
  ],
  "HelloKitty Z7": [
    "Hello Kitty Z7",
    "HelloKitty Z7"
  ],
  "HelloKitty头饰": [
    "Hello Kitty Headband",
    "HelloKitty 머리띠"
  ],
  "HelloKitty手杖": [
    "Hello Kitty Cane",
    "HelloKitty 지팡이"
  ],
  "HelloKitty气球": [
    "Hello Kitty Balloon",
    "헬로키티 풍선"
  ],
  "HelloKitty气球束": [
    "Hello Kitty Balloon Bundle",
    "HelloKitty 풍선번들"
  ],
  "I Love U头饰": [
    "I Love U Headband",
    "I Love U 머리띠"
  ],
  "JIU 宝石": [
    "JIU Gem",
    "JIU 보석"
  ],
  "JIU 引擎卡片": [
    "JIU Engine Card",
    "JIU 엔진 카드"
  ],
  "K1": [
    "K1",
    "K1"
  ],
  "K1头饰": [
    "K1 Headband",
    "K1 머리띠"
  ],
  "K1气球": [
    "K1 Balloon",
    "K1 풍선"
  ],
  "K1车牌": [
    "K1 license plate",
    "K1 번호판"
  ],
  "K1黄金斗篷宝宝": [
    "K1 Gold Cloak Bazzi",
    "K1 골드망토배찌"
  ],
  "KCL X": [
    "KCL X",
    "KCL X"
  ],
  "KCL 头饰": [
    "KCL Headband",
    "KCL 머리띠"
  ],
  "KCL 手杖": [
    "KCL Cane",
    "KCL 지팡이"
  ],
  "KCL 气球": [
    "KCL Balloon",
    "KCL 풍선"
  ],
  "KO气球": [
    "KO Balloon",
    "KO 풍선"
  ],
  "L1临时驾照": [
    "L1 temporary driver’s license",
    "L1 임시 운전면허증"
  ],
  "L1车手气球": [
    "L1 driver Balloon",
    "L1 드라이버 풍선"
  ],
  "L2临时驾驶执照": [
    "L2 provisional driving license",
    "L2 임시 운전면허증"
  ],
  "L2车手气球": [
    "L2 driver Balloon",
    "L2 드라이버 풍선"
  ],
  "L3临时驾驶执照": [
    "L3 provisional driving license",
    "L3 임시 운전면허증"
  ],
  "L3车手气球": [
    "L3 driver Balloon",
    "L3 드라이버 풍선"
  ],
  "L4HC V1": [
    "L4HC V1",
    "L4HC V1"
  ],
  "LOVE半心宝石": [
    "LOVE Half Heart Gem",
    "LOVE 하프하트젬"
  ],
  "LOVE宝石": [
    "LOVE GEM",
    "사랑의 보석"
  ],
  "LoveMe": [
    "Love Me",
    "LoveMe"
  ],
  "LoveMe显示牌": [
    "Love Me display sign",
    "LoveMe 표시판"
  ],
  "M4手杖": [
    "M4 Cane",
    "M4 지팡이"
  ],
  "MINI COOPER": [
    "MINI COOPER",
    "MINI COOPER"
  ],
  "MINI COOPER-B": [
    "MINI COOPER-B",
    "MINI COOPER-B"
  ],
  "MINI COOPER-SS": [
    "MINI COOPER-SS",
    "MINI COOPER-SS"
  ],
  "MINI COOPER-X": [
    "MINI COOPER-X",
    "MINI COOPER-X"
  ],
  "MINI 宝石": [
    "MINI GEM",
    "미니 보석"
  ],
  "MINI气球": [
    "MINI Balloon",
    "미니 풍선"
  ],
  "MINI车牌": [
    "MINI license plate",
    "MINI 번호판"
  ],
  "MINI－B宝石": [
    "MINI-B Gemstone",
    "MINI-B 원석"
  ],
  "MINI－X宝石": [
    "MINI－X Gem",
    "MINI-X 보석"
  ],
  "NEW尼欧": [
    "NEW Neo",
    "NEW네오"
  ],
  "NEW怀表手杖": [
    "NEW Pocket Watch Cane",
    "NEW 회중시계 지팡이"
  ],
  "NEW车队赛气球": [
    "NEW Team Racing Balloon",
    "NEW팀레이싱 풍선"
  ],
  "NEW车队赛车牌": [
    "NEW Team Race Plate",
    "NEW 팀 레이스 번호판"
  ],
  "New R8": [
    "New R8",
    "New R8"
  ],
  "New R8 B引擎": [
    "New R8 B Engine",
    "새로운 R8 B 엔진"
  ],
  "New R8 B车灯": [
    "New R8 B car light",
    "신형 R8 B 자동차 조명"
  ],
  "New R8 B车身": [
    "New R8 B body",
    "새로운 R8 B 바디"
  ],
  "New R8 B轮胎": [
    "New R8 B Tire",
    "새 R8 B 타이어"
  ],
  "New R8 C引擎": [
    "New R8 C Engine",
    "새로운 R8 C 엔진"
  ],
  "New R8 C车灯": [
    "New R8 C headlight",
    "신형 R8 C 헤드라이트"
  ],
  "New R8 C车身": [
    "New R8 C Body",
    "새로운 R8 C 바디"
  ],
  "New R8 C轮胎": [
    "New R8 C Tire",
    "새 R8 C 타이어"
  ],
  "New R8 H引擎": [
    "New R8 H Engine",
    "새로운 R8 H 엔진"
  ],
  "New R8 H车灯": [
    "New R8 H headlight",
    "신형 R8 H 헤드라이트"
  ],
  "New R8 H车身": [
    "New R8 H body",
    "새로운 R8 H 바디"
  ],
  "New R8 H轮胎": [
    "New R8 H Tire",
    "새 R8 H 타이어"
  ],
  "New R8 S引擎": [
    "New R8 S Engine",
    "새로운 R8 S 엔진"
  ],
  "New R8 S车灯": [
    "New R8 S car light",
    "신형 R8 S 자동차 조명"
  ],
  "New R8 S车身": [
    "New R8 S body",
    "새로운 R8 S 바디"
  ],
  "New R8 S轮胎": [
    "New R8 S Tires",
    "새로운 R8 S 타이어"
  ],
  "New R8-B": [
    "New R8-B",
    "New R8-B"
  ],
  "New R8-C": [
    "New R8-C",
    "New R8-C"
  ],
  "New R8-H": [
    "New R8-H",
    "New R8-H"
  ],
  "New R8-S": [
    "New R8-S",
    "New R8-S"
  ],
  "New R8-中国龙": [
    "New R8-Chinese Dragon",
    "신형 R8-차이니즈 드래곤"
  ],
  "New R8引擎": [
    "New R8 Engine",
    "새로운 R8 엔진"
  ],
  "New R8车灯": [
    "New R8 headlights",
    "새로운 R8 헤드라이트"
  ],
  "New R8车身": [
    "New R8 body",
    "새로운 R8 바디"
  ],
  "New R8轮胎": [
    "New R8 Tires",
    "새 R8 타이어"
  ],
  "New宝宝": [
    "New Bazzi",
    "뉴배찌"
  ],
  "New棉花糖": [
    "New Cotton",
    "뉴코튼"
  ],
  "New棉花糖-B": [
    "New Cotton-B",
    "뉴코튼-B"
  ],
  "New棉花糖-S": [
    "New Cotton-S",
    "뉴코튼-S"
  ],
  "New棉花糖Black": [
    "New Cotton Black",
    "뉴코튼블랙"
  ],
  "New棉花糖Black-B": [
    "New Cotton Black-B",
    "뉴코튼블랙-B"
  ],
  "New棉花糖Black-S": [
    "New Cotton Black-S",
    "뉴코튼Black-S"
  ],
  "New棉花糖Blue": [
    "New Cotton Blue",
    "뉴코튼블루"
  ],
  "New棉花糖Blue-B": [
    "New Cotton Blue-B",
    "뉴코튼Blue-B"
  ],
  "New棉花糖Blue-S": [
    "New Cotton Blue-S",
    "뉴코튼Blue-S"
  ],
  "New棉花糖PB": [
    "New Cotton PB",
    "뉴코튼PB"
  ],
  "New棉花糖PS": [
    "New Cotton PS",
    "뉴코튼PS"
  ],
  "New棉花糖Red": [
    "New Cotton Red",
    "뉴코튼레드"
  ],
  "New棉花糖头饰": [
    "New Cotton Headband",
    "뉴코튼 머리띠"
  ],
  "New棉花糖气球": [
    "New Cotton Balloon",
    "뉴코튼 풍선"
  ],
  "New棉花糖黄金版": [
    "New Cotton Gold Edition",
    "뉴코튼골드 에디션"
  ],
  "New棉花糖黄金版-B": [
    "New Cotton Gold Edition-B",
    "뉴코튼골드에디션-B"
  ],
  "New棉花糖黄金版-H": [
    "New Cotton Gold Edition-H",
    "뉴코튼골드에디션-H"
  ],
  "New棉花糖黄金版-S": [
    "New Cotton Gold Edition-S",
    "뉴코튼골드에디션-S"
  ],
  "New熊猫宝宝": [
    "New Panda Bazzi",
    "뉴판다배찌"
  ],
  "No.1车队炫光": [
    "No.1 Team Aura",
    "1위 팀 오라"
  ],
  "P-极冰等离子 V1": [
    "P-Polar Ice Plasma V1",
    "P-극성 얼음 플라즈마 V1"
  ],
  "PRO宝石": [
    "PRO Gem",
    "PRO 젬"
  ],
  "PRO气球": [
    "PRO Balloon",
    "PRO 풍선"
  ],
  "PRO车魂石": [
    "PRO Car Soul Stone",
    "PRO 카 소울스톤"
  ],
  "Q博士": [
    "Dr. Q",
    "Q 박사"
  ],
  "Q博士气球": [
    "Dr. Q Balloon",
    "Q 박사 풍선"
  ],
  "Q弹香肠气球": [
    "Q Bomb Sausage Balloon",
    "Q 폭탄 소시지 풍선"
  ],
  "R4宝石": [
    "R4 Gem",
    "R4 보석"
  ],
  "R4气球": [
    "R4 Balloon",
    "R4 풍선"
  ],
  "R4车魂石": [
    "R4 Car Soul Stone",
    "R4 자동차 소울스톤"
  ],
  "R8 Z7": [
    "R8 Z7",
    "R8 Z7"
  ],
  "R8 迅": [
    "R8 XUN",
    "R8 XUN"
  ],
  "R8-9": [
    "R8-9",
    "R8-9"
  ],
  "R8-9制动": [
    "R8-9 Brake",
    "R8-9 브레이크"
  ],
  "R8-9加速器": [
    "R8-9 accelerator",
    "R8-9 가속기"
  ],
  "R8-9引擎": [
    "R8-9 Engine",
    "R8-9 엔진"
  ],
  "R8-9车体": [
    "R8-9 body",
    "R8-9 본체"
  ],
  "R8-9车灯": [
    "R8-9 car light",
    "R8-9 자동차 조명"
  ],
  "R8-9轮胎": [
    "R8-9 Tire",
    "R8-9 타이어"
  ],
  "R8-V1": [
    "R8-V1",
    "R8-V1"
  ],
  "R8-X": [
    "R8-X",
    "R8-X"
  ],
  "R8-X卡片": [
    "R8-X Card",
    "R8-X 카드"
  ],
  "R8-X引擎": [
    "R8-X Engine",
    "R8-X 엔진"
  ],
  "R8-X车体": [
    "R8-X body",
    "R8-X 본체"
  ],
  "R8-X车灯": [
    "R8-X Car Light",
    "R8-X 자동차 조명"
  ],
  "R8-X轮胎": [
    "R8-X Tire",
    "R8-X 타이어"
  ],
  "R8-中国龙 V1": [
    "R8-Chinese Dragon V1",
    "R8-차이니즈 드래곤 V1"
  ],
  "R8引擎": [
    "R8 Engine",
    "R8 엔진"
  ],
  "R8车体": [
    "R8 Body",
    "R8 바디"
  ],
  "R8车灯": [
    "R8 car light",
    "R8 자동차 조명"
  ],
  "R8轮胎": [
    "R8 tires",
    "R8 타이어"
  ],
  "ROG气球": [
    "ROG Balloon",
    "ROG 풍선"
  ],
  "RP气球": [
    "RP Balloon",
    "RP 풍선"
  ],
  "R军团手杖": [
    "R Legion Cane",
    "R 군단 지팡이"
  ],
  "R博士": [
    "Dr. R",
    "닥터 R"
  ],
  "R博士升级装备": [
    "Dr. R upgrades equipment",
    "닥터 R장비 업그레이드"
  ],
  "R博士头饰": [
    "Dr. R Headband",
    "닥터 R 머리띠"
  ],
  "R博士气球": [
    "Dr. R Balloon",
    "닥터 R 풍선"
  ],
  "R博士海盗气球": [
    "Dr. R Pirate Balloon",
    "닥터 R해적 풍선"
  ],
  "R博士海盗装": [
    "Dr. R Pirate",
    "닥터 R해적 복장"
  ],
  "R博士特制轮胎": [
    "Dr. R special tire",
    "닥터 R 특수 타이어"
  ],
  "R飞碟手杖": [
    "RUFO Cane",
    "R비행접시 지팡이"
  ],
  "SONATA N Line": [
    "SONATA N Line",
    "SONATA N Line"
  ],
  "SR 宝石": [
    "SR Gem",
    "SR 보석"
  ],
  "SR 引擎卡片": [
    "SR Engine Card",
    "SR 엔진 카드"
  ],
  "SR宝石": [
    "SR Gem",
    "SR 보석"
  ],
  "SR气球": [
    "SR Balloon",
    "SR 풍선"
  ],
  "SR车魂石": [
    "SR Car Soul Stone",
    "SR 자동차 소울스톤"
  ],
  "SVIP通行证手杖": [
    "SVIP Pass Cane",
    "SVIP 패스 지팡이"
  ],
  "SWORD": [
    "SWORD",
    "SWORD"
  ],
  "SWORD V1": [
    "SWORD V1",
    "SWORD V1"
  ],
  "SWORD 头饰": [
    "SWORD Headband",
    "SWORD 머리띠"
  ],
  "SWORD 气球": [
    "SWORD Balloon",
    "소드 풍선"
  ],
  "Spyder HT": [
    "Spyder HT",
    "Spyder HT"
  ],
  "Spyder HT-B": [
    "Spyder HT-B",
    "Spyder HT-B"
  ],
  "Spyder HT-Blue": [
    "Spyder HT-Blue",
    "Spyder HT-Blue"
  ],
  "Spyder HT-S": [
    "Spyder HT-S",
    "Spyder HT-S"
  ],
  "Spyder HT经典": [
    "Spyder HT Classic",
    "스파이더 HT 클래식"
  ],
  "Spyder HT经典 气球": [
    "Spyder HT Classic Balloon",
    "스파이더 HT 클래식 풍선"
  ],
  "S宝石": [
    "S Gem",
    "S 보석"
  ],
  "TGG摩托 9": [
    "TGG Motorcycle 9",
    "TGG 모터사이클 9"
  ],
  "TOP  100车辆齿轮": [
    "TOP 100 Vehicle Gear",
    "TOP 100 차량 기어"
  ],
  "TOP  50车辆齿轮": [
    "TOP 50 Vehicle Gears",
    "TOP 50 차량 기어"
  ],
  "TOP 100 启动器": [
    "TOP 100 Launcher",
    "TOP 100 실행기"
  ],
  "TOP 100 气球": [
    "TOP 100 Balloon",
    "TOP 100 풍선"
  ],
  "TOP 100车辆齿轮": [
    "TOP 100 Vehicle Gear",
    "TOP 100 차량 기어"
  ],
  "TOP 150 启动器": [
    "TOP 150 Launcher",
    "TOP 150 실행기"
  ],
  "TOP 150 气球": [
    "TOP 150 Balloon",
    "TOP 150 풍선"
  ],
  "TOP 150车辆齿轮": [
    "TOP 150 Vehicle Gear",
    "TOP 150 차량 기어"
  ],
  "TOP 200车辆齿轮": [
    "TOP 200 Vehicle Gear",
    "TOP 200 차량 기어"
  ],
  "TOP 30 启动器": [
    "TOP 30 Launcher",
    "TOP 30 실행기"
  ],
  "TOP 30车辆齿轮": [
    "TOP 30 Vehicle Gear",
    "TOP 30 차량 기어"
  ],
  "TOP 50 启动器": [
    "TOP 50 Launcher",
    "TOP 50 실행기"
  ],
  "TOP 50 气球": [
    "TOP 50 Balloon",
    "TOP 50 풍선"
  ],
  "TOP 50车辆齿轮": [
    "TOP 50 Vehicle Gears",
    "TOP 50 차량 기어"
  ],
  "V1 %s 加速器 %d": [
    "V1 %s accelerator %d",
    "V1 %s 가속기 %d"
  ],
  "V1 %s 引擎 %d": [
    "V1 %s engine %d",
    "V1 %s 엔진 %d"
  ],
  "V1 %s 方向盘 %d": [
    "V1 %s steering wheel %d",
    "V1 %s 핸들 %d"
  ],
  "V1 %s 车轮 %d": [
    "V1 %s wheel %d",
    "V1 %s 휠 %d"
  ],
  "V1 TOP盒": [
    "V1 TOP box",
    "V1 탑박스"
  ],
  "V1 人气稀有车辆兑换券": [
    "V1 Popular Rare Vehicle Voucher",
    "V1 인기 희귀 차량 바우처"
  ],
  "V1 冰河车灯部件": [
    "V1 Glacier Headlight Part",
    "V1 글레이셔 라이트 부품"
  ],
  "V1 冰蓝色车灯部件": [
    "V1 Ice Blue Headlight Part",
    "V1 아이스 블루 라이트 부품"
  ],
  "V1 加速器部件箱": [
    "V1 Accelerator Parts Box",
    "V1 가속기 부품 상자"
  ],
  "V1 夜空车膜": [
    "V1 Night Sky Wrap",
    "V1 나이트스카이랩핑"
  ],
  "V1 幸运稀有车辆兑换券": [
    "V1 Lucky Rare Vehicle Voucher",
    "V1 행운의 희귀 차량 바우처"
  ],
  "V1 幻彩车膜": [
    "V1 Symphony Wrap",
    "V1 심포니 랩핑"
  ],
  "V1 引擎部件箱": [
    "V1 Engine Parts Box",
    "V1 엔진 부품 상자"
  ],
  "V1 彩虹车膜": [
    "V1 Rainbow Wrap",
    "V1 레인보우랩핑"
  ],
  "V1 心愿稀有车辆兑换券": [
    "V1 Wish Rare Vehicle Exchange Coupon",
    "V1 Wish 희귀 차량 교환권"
  ],
  "V1 快乐稀有车辆兑换券": [
    "V1 Happy Rare Vehicle Exchange Voucher",
    "V1 해피 희귀 차량 교환권"
  ],
  "V1 方向盘部件箱": [
    "V1 Steering Wheel Parts Box",
    "V1 스티어링 휠 부품 상자"
  ],
  "V1 星空蓝车膜": [
    "V1 Starry Sky Blue Wrap",
    "V1 Starry Sky Blue랩핑"
  ],
  "V1 春风绿车灯部件": [
    "V1 Spring Breeze Green Headlight Part",
    "V1 봄바람 그린라이트 부품"
  ],
  "V1 暗灰车膜": [
    "V1 Dark Gray Wrap",
    "V1 다크그레이랩핑"
  ],
  "V1 暗琥珀车膜": [
    "V1 Dark Amber Wrap",
    "V1 다크앰버랩핑"
  ],
  "V1 极光红车膜": [
    "V1 Aurora Red Wrap",
    "V1 오로라 레드랩핑"
  ],
  "V1 极光绿车膜": [
    "V1 Aurora Green Wrap",
    "V1 오로라 그린랩핑"
  ],
  "V1 柠檬车灯部件": [
    "V1 Lemon Headlight Part",
    "V1 레몬라이트 부품"
  ],
  "V1 橘色车膜": [
    "V1 Orange Wrap",
    "V1 오렌지랩핑"
  ],
  "V1 橙色车灯部件": [
    "V1 Orange Headlight Part",
    "V1 오렌지 라이트 부품"
  ],
  "V1 橙色车膜": [
    "V1 Orange Wrap",
    "V1 오렌지랩핑"
  ],
  "V1 海洋车灯部件": [
    "V1 Ocean Headlight Part",
    "V1 오션 라이트 부품"
  ],
  "V1 海洋车膜": [
    "V1 Ocean Wrap",
    "V1 오션랩핑"
  ],
  "V1 淡紫色车灯部件": [
    "V1 Lilac Headlight Part",
    "V1 라일락 라이트 부품"
  ],
  "V1 淡紫色车膜": [
    "V1 Lilac Wrap",
    "V1 라일락 랩핑"
  ],
  "V1 深粉色车灯部件": [
    "V1 Dark Pink Headlight Part",
    "V1 다크핑크 라이트 부품"
  ],
  "V1 深红色车灯部件": [
    "V1 Dark Red Headlight Part",
    "V1 딥레드 라이트 부품"
  ],
  "V1 深蓝色车灯部件": [
    "V1 Dark Blue Headlight Part",
    "V1 다크블루 라이트 부품"
  ],
  "V1 深黄色车膜": [
    "V1 Dark Yellow Wrap",
    "V1 진한 노란색 랩핑"
  ],
  "V1 灰色车灯部件": [
    "V1 Gray Headlight Part",
    "V1 그레이 라이트 부품"
  ],
  "V1 烈焰车膜": [
    "V1 Flame Wrap",
    "V1 플레임랩핑"
  ],
  "V1 熔岩车膜": [
    "V1 Lava Wrap",
    "V1 라바랩핑"
  ],
  "V1 特别盒": [
    "V1 Special Box",
    "V1 스페셜 박스"
  ],
  "V1 特殊部件箱": [
    "V1 Special Parts Box",
    "V1 특수 부품 상자"
  ],
  "V1 玫瑰红车膜": [
    "V1 Rose Red Wrap",
    "V1 로즈 레드 랩핑"
  ],
  "V1 珊瑚色车灯部件": [
    "V1 Coral Headlight Part",
    "V1 코랄 컬러 라이트 부품"
  ],
  "V1 白色车灯部件": [
    "V1 White Headlight Part",
    "V1 흰색 라이트 부품"
  ],
  "V1 粉色车灯部件": [
    "V1 Pink Headlight Part",
    "V1 핑크 라이트 부품"
  ],
  "V1 紫色车灯部件": [
    "V1 Purple Headlight Part",
    "V1 보라색 라이트 부품"
  ],
  "V1 紫色车膜": [
    "V1 Purple Wrap",
    "V1 퍼플랩핑"
  ],
  "V1 红色车灯部件": [
    "V1 Red Headlight Part",
    "V1 레드 라이트 부품"
  ],
  "V1 终极车辆兑换券": [
    "V1 Ultimate Vehicle Voucher",
    "V1 Ultimate Vehicle 바우처"
  ],
  "V1 终极车辆箱": [
    "V1 Ultimate Vehicle Box",
    "V1 궁극의 차량 상자"
  ],
  "V1 绿色车灯部件": [
    "V1 Green Headlight Part",
    "V1 그린 라이트 부품"
  ],
  "V1 荧光黄车灯部件": [
    "V1 Fluorescent Yellow Headlight Part",
    "V1 형광 노란색 라이트 부품"
  ],
  "V1 葡萄色车灯部件": [
    "V1 Grape Headlight Part",
    "V1 포도색 라이트 부품"
  ],
  "V1 蓝色车灯部件": [
    "V1 Blue Headlight Part",
    "V1 블루 라이트 부품"
  ],
  "V1 车灯车膜": [
    "V1 Car Light Wrap",
    "V1 자동차 라이트 랩핑"
  ],
  "V1 车轮部件箱": [
    "V1 Wheel Parts Box",
    "V1 휠 부품 상자"
  ],
  "V1 车辆箱": [
    "V1 Vehicle Box",
    "V1 차량 상자"
  ],
  "V1 车辆限定箱": [
    "V1 Vehicle Limited Box",
    "V1 차량 한정 박스"
  ],
  "V1 部件碎片": [
    "V1 Part Fragment",
    "V1 파츠 조각"
  ],
  "V1 金光黄车膜": [
    "V1 Golden Yellow Wrap",
    "V1 골든옐로우 랩핑"
  ],
  "V1 金色车灯部件": [
    "V1 Golden Headlight Part",
    "V1 골든 라이트 부품"
  ],
  "V1 镀铬车膜": [
    "V1 Chrome Wrap",
    "V1 크롬 도금 랩핑"
  ],
  "V1 闪耀紫车膜": [
    "V1 Sparkling Purple Wrap",
    "V1 샤이닝 퍼플 랩핑"
  ],
  "V1 香草车灯部件": [
    "V1 Vanilla Headlight Part",
    "V1 바닐라 라이트 부품"
  ],
  "V1 黄色车灯部件": [
    "V1 Yellow Headlight Part",
    "V1 노란색 라이트 부품"
  ],
  "V1 黄色车膜": [
    "V1 Yellow Wrap",
    "V1 옐로우랩핑"
  ],
  "V1 黑色镀铬车膜": [
    "V1 Black Chrome Wrap",
    "V1 블랙크롬 랩핑"
  ],
  "V1 합성 더미 S코인1": [
    "V1 Synthesis Dummy S-Coin 1",
    "V1 합성 더미 S코인1"
  ],
  "V1 합성 더미 S코인2": [
    "V1 Synthesis Dummy S-Coin 2",
    "V1 합성 더미 S코인2"
  ],
  "V1 합성 더미 S코인3": [
    "V1 Synthesis Dummy S-Coin 3",
    "V1 합성 더미 S코인3"
  ],
  "V1 합성 테이블": [
    "V1 Synthesis Table",
    "V1 합성 테이블"
  ],
  "V1、迅 稀有幸运礼盒": [
    "V1, XUN Rare Lucky Gift Box",
    "V1, XUN 희귀 행운 선물 상자"
  ],
  "V1稀有无限制幸运箱": [
    "V1 Rare Unlimited Lucky Box",
    "V1 레어 무제한 럭키박스"
  ],
  "VIP 印章": [
    "VIP Seal",
    "VIP 인장"
  ],
  "VIP 小屋背景": [
    "VIP Room Background",
    "VIP 마이룸 배경"
  ],
  "VIP 彩色启动器": [
    "VIP Color Launcher",
    "VIP 컬러 런처"
  ],
  "VIP 金色启动器": [
    "VIP Golden Launcher",
    "VIP 골든 런처"
  ],
  "VIP 银色启动器": [
    "VIP Silver Launcher",
    "VIP 실버 런처"
  ],
  "VIP会员气球": [
    "VIP Member Balloon",
    "VIP회원 풍선"
  ],
  "VIP券": [
    "VIP Coupon",
    "VIP 쿠폰"
  ],
  "VIP宝宝": [
    "VIP Bazzi",
    "VIP배찌"
  ],
  "VIP宠物": [
    "VIP Pet",
    "VIP 애완동물"
  ],
  "VIP尊贵头饰": [
    "VIP distinguished Headband",
    "VIP 프리미엄 머리띠"
  ],
  "VIP尊贵气球": [
    "VIP Distinguished Balloon",
    "VIP 풍선"
  ],
  "VIP气球": [
    "VIP Balloon",
    "VIP 풍선"
  ],
  "VIP白色喷漆": [
    "VIP White Paint",
    "VIP 화이트 페인트"
  ],
  "VIP白色染色剂": [
    "VIP White Dye",
    "VIP화이트 염색약"
  ],
  "VIP礼物盒": [
    "VIP Gift Box",
    "VIP 선물 상자"
  ],
  "VIP车手栏背景": [
    "VIP Rider Slot Background",
    "VIP라이더 배당 배경"
  ],
  "VIP车牌": [
    "VIP license plate",
    "VIP 번호판"
  ],
  "VIP酷币卡": [
    "VIPK-Coin Card",
    "VIPK 코인카드"
  ],
  "VIP银色水气球": [
    "VIP Silver Water Balloon",
    "VIP 실버 물 풍선"
  ],
  "VIP飞行宠物": [
    "VIP Flying Pet",
    "VIP 비행 애완동물"
  ],
  "VIP黄金喷漆": [
    "VIP Gold Paint",
    "VIP 골드 페인트"
  ],
  "VIP黄金染色剂": [
    "VIP Gold Dye",
    "VIP 골드 염색약"
  ],
  "WKC 奖牌": [
    "WKC Medal",
    "WKC 메달"
  ],
  "WKC主题气球": [
    "WKC Theme Balloon",
    "WKC 테마 풍선"
  ],
  "WKC冠军头饰": [
    "WKC Champion Headband",
    "WKC 챔피언 머리띠"
  ],
  "WKC奖杯手杖": [
    "WKC Trophy Cane",
    "WKC 트로피 지팡이"
  ],
  "X %s 加速器 %d": [
    "X %s accelerator %d",
    "X %s 가속기 %d"
  ],
  "X %s 引擎 %d": [
    "X %s engine %d",
    "X %s 엔진 %d"
  ],
  "X %s 方向盘 %d": [
    "X %s steering wheel %d",
    "X %s 핸들 %d"
  ],
  "X %s 车轮 %d": [
    "X %s wheel %d",
    "X %s 휠 %d"
  ],
  "X 宝石": [
    "X Gem",
    "X 보석"
  ],
  "X 引擎卡片": [
    "X Engine Card",
    "X 엔진 카드"
  ],
  "X 引擎小屋": [
    "X Engine Cabin",
    "X 엔진 캐빈"
  ],
  "X 箱": [
    "X box",
    "X박스"
  ],
  "X 终极车辆兑换券": [
    "X Ultimate Vehicle Voucher",
    "X 최종 차량 바우처"
  ],
  "X 车辆卡片兑换券": [
    "X Vehicle Card Exchange Voucher",
    "X 차량카드 교환권"
  ],
  "X 部件碎片": [
    "X Part Fragment",
    "X 파츠 조각"
  ],
  "X10 Z7": [
    "X10 Z7",
    "X10 Z7"
  ],
  "X10 暗黑 迅": [
    "X10 Dark XUN",
    "X10 다크 XUN"
  ],
  "X10 狂野 迅": [
    "X10 Wild XUN",
    "X10 와일드 XUN"
  ],
  "X代概念摩托": [
    "X generation concept motorcycle",
    "X세대 컨셉 오토바이"
  ],
  "X代概念摩托碎片": [
    "X generation concept motorcycle fragments",
    "X세대 컨셉 오토바이 파편"
  ],
  "YOU半心宝石": [
    "YOUHALF HEART GEM",
    "YOUHALF 하트 젬"
  ],
  "YOU宝石": [
    "YOU Gem",
    "당신의 보석"
  ],
  "Z7 宝石": [
    "Z7 Gem",
    "Z7 보석"
  ],
  "Z7 引擎卡片": [
    "Z7 Engine Card",
    "Z7 엔진 카드"
  ],
  "[TOP 30车辆齿轮]": [
    "[TOP 30 Vehicle Gear]",
    "[차량 장비 TOP 30]"
  ],
  "[旧] 豪华通行证": [
    "[Old] Deluxe Pass",
    "[구] 디럭스 패스"
  ],
  "[旧] 通行证升级券": [
    "[Old] Pass Upgrade Coupon",
    "[구] 패스 업그레이드 쿠폰"
  ],
  "[旧] 黄金骑士 X卡片": [
    "[Old] Gold Knight X Card",
    "[구] 골드기사 X 카드"
  ],
  "[旧] 黄金鱼饵": [
    "[Old] Golden Fishing Bait",
    "[기존] 황금낚시미끼"
  ],
  "[概率UP]V1 终极车辆箱": [
    "[Probability UP]V1 Ultimate Vehicle Box",
    "[확률 UP]V1 궁극의 차량 상자"
  ],
  "[活动] X 引擎卡片": [
    "[Event] X Engine Card",
    "[이벤트] X 엔진 카드"
  ],
  "[活动] 怀旧终极车自选券": [
    "[Event] Nostalgic Ultimate Car Voucher",
    "[이벤트] 향수를 불러일으키는 궁극의 자동차 상품권"
  ],
  "[活动]先驱者幸运宝石": [
    "[Event] Pioneer Lucky Gem",
    "[이벤트] 개척자 럭키젬"
  ],
  "[活动]光明骑士幸运宝石": [
    "[Event] Bright Knight Lucky Gem",
    "[이벤트] 빛나는 기사럭키젬"
  ],
  "[活动]八卦幸运宝石": [
    "[Event] Bagua Lucky Gem",
    "[이벤트] 팔괘 행운의 보석"
  ],
  "[活动]凌凌的幸运宝石": [
    "[Event] Lingling’s Lucky Gem",
    "[이벤트]링링의 행운의 보석"
  ],
  "[活动]千里马幸运宝石": [
    "[Event] Chollima Lucky Gem",
    "[이벤트] 천리마 행운의 보석"
  ],
  "[活动]圣诞礼物": [
    "[Event] Christmas Gift",
    "[이벤트] 크리스마스 선물"
  ],
  "[活动]夏日寻宝放大镜": [
    "[Event] Summer Treasure Hunt Magnifying Glass",
    "[이벤트] 여름 보물찾기 돋보기"
  ],
  "[活动]奇迹挚爱礼盒": [
    "[Event] Miracle Love Gift Box",
    "[이벤트] 기적의 사랑 선물상자"
  ],
  "[活动]嫦娥的幸运宝石": [
    "[Event] Chang’e’s Lucky Gem",
    "[이벤트] 창어의 행운의 보석"
  ],
  "[活动]尖锋 迅箱": [
    "[Event]Saber XUN Box",
    "[이벤트]세이버 XUN 박스"
  ],
  "[活动]幸运红星宝石": [
    "[Event] Lucky Red Star Gem",
    "[이벤트] 럭키 레드 스타 젬"
  ],
  "[活动]幸运金色星星宝石": [
    "[Event] Lucky Golden Star Gem",
    "[이벤트] 행운의 황금별 보석"
  ],
  "[活动]战斗箱": [
    "[Event] Battle Box",
    "[이벤트] 배틀박스"
  ],
  "[活动]无限制飞行宠物齿轮": [
    "[Event] Unlimited Flying Pet Gear",
    "[이벤트] 비행펫 기어 무제한"
  ],
  "[活动]时间沙漏": [
    "[Activity] Time Hourglass",
    "[활동] 시간 모래시계"
  ],
  "[活动]春节寻宝放大镜": [
    "[Event] Spring Festival Treasure Hunt Magnifying Glass",
    "[이벤트] 설날 보물찾기 돋보기"
  ],
  "[活动]期限制飞行宠物齿轮": [
    "[Event] Limited Flying Pet Gear",
    "[이벤트] 한정 비행 펫 기어"
  ],
  "[活动]枫叶箱": [
    "[Event] Maple Leaf Box",
    "[이벤트] 단풍잎 상자"
  ],
  "[活动]查尔斯的幸运宝石": [
    "[Event] Charles’ Lucky Gem",
    "[이벤트] 찰스의 행운의 보석"
  ],
  "[活动]残破玩偶箱": [
    "[Event] Broken Doll Box",
    "[이벤트] 부서진 인형 상자"
  ],
  "[活动]洛奇音乐盒": [
    "[Event] Rocky Music Box",
    "[이벤트]록키오르골"
  ],
  "[活动]海洋寻宝放大镜": [
    "[Activity] Ocean Treasure Hunt Magnifying Glass",
    "[활동] 해양 보물찾기 돋보기"
  ],
  "[活动]涂鸦魔方": [
    "[Event] Graffiti Rubik's Cube",
    "[이벤트] 그래피티 루빅스 큐브"
  ],
  "[活动]清明手杖": [
    "[Event] Qingming Cane",
    "[이벤트] 청명절 지팡이"
  ],
  "[活动]疾影幸运宝石": [
    "[Event] Shadow Lucky Gem",
    "[이벤트] 섀도우 럭키젬"
  ],
  "[活动]竹宝捆": [
    "[Event] Bamboo Bundle",
    "[이벤트] 대나무 꾸러미"
  ],
  "[活动]等离子 迅箱": [
    "[Event] Plasma XUN Box",
    "[이벤트] 플라즈마 XUN 상자"
  ],
  "[活动]装饰道具齿轮": [
    "[Event] Decoration prop gear",
    "[이벤트] 장식 소품 기어"
  ],
  "[活动]野兽幸运宝石": [
    "[Event] Beast Lucky Gem",
    "[이벤트] 야수 행운의 보석"
  ],
  "[活动]高级端午礼盒": [
    "[Event] Premium Dragon Boat Festival Gift Box",
    "[이벤트] 프리미엄 단오절 선물상자"
  ],
  "[活动]齿轮碎片": [
    "[Event] Gear Fragment",
    "[이벤트] 장비 파편"
  ],
  "[特殊]残破玩偶箱": [
    "[Special] Broken Doll Box",
    "[특집] 부서진 인형 상자"
  ],
  "[特殊通行证]V1 终极车辆箱": [
    "[Special Pass]V1 Ultimate Vehicle Box",
    "[스페셜 패스]V1 얼티밋 차량 박스"
  ],
  "[特级]升级奖励": [
    "[Special level] Upgrade reward",
    "[특수 레벨] 업그레이드 보상"
  ],
  "[礼物]情侣升级卡": [
    "[Gift] Couple Upgrade Card",
    "[선물] 커플 업그레이드 카드"
  ],
  "[竞速]无限制飞行宠物箱": [
    "[Racing] Unlimited Flying Pet Box",
    "[레이싱] 비행 펫 상자 무제한"
  ],
  "[补给]升级奖励": [
    "[Supply] Upgrade Reward",
    "[보급] 업그레이드 보상"
  ],
  "[赠送]先驱者幸运宝石": [
    "[Gift] Pioneer Lucky Gem",
    "[선물] 개척자 럭키젬"
  ],
  "[赠送]八卦幸运宝石": [
    "[Gift] Bagua Lucky Gem",
    "[선물] 팔괘행운석"
  ],
  "[赠送]千里马幸运宝石": [
    "[Gift] Chollima Lucky Gem",
    "[선물] 천리마 행운의 보석"
  ],
  "[赠送]嫦娥的幸运宝石": [
    "[Gift] Chang’e’s lucky gem",
    "[선물] 항아의 행운의 보석"
  ],
  "[赠送]疾影幸运宝石": [
    "[Gift] Shadow Lucky Gem",
    "[선물] 섀도우 럭키젬"
  ],
  "[赠送]野兽幸运宝石": [
    "[Gift] Beast Lucky Gem",
    "[선물] 비스트 럭키젬"
  ],
  "[道具]无限制飞行宠物箱": [
    "[Props] Unlimited flying pet box",
    "[소품] 날아다니는 펫 상자 무제한"
  ],
  "demon(only brodi)": [
    "Demon(only brodi)",
    "demon(only brodi)"
  ],
  "dracula(only dao)": [
    "Dracula(only dao)",
    "dracula(only dao)"
  ],
  "franken(only tutu)": [
    "Franken(only tutu)",
    "franken(only tutu)"
  ],
  "kart Queen 头饰": [
    "Kart Queen Headband",
    "카트 퀸 머리띠"
  ],
  "kart Queen 手杖": [
    "Kart Queen Cane",
    "카트 퀸 지팡이"
  ],
  "kart Queen 气球": [
    "Kart Queen Balloon",
    "카트 여왕 풍선"
  ],
  "passcoin": [
    "Passcoin",
    "passcoin"
  ],
  "pumpkin ghost NPC band": [
    "Pumpkin ghost NPC band",
    "pumpkin ghost NPC band"
  ],
  "pumpkinGhost(only dao)": [
    "Pumpkin Ghost(only dao)",
    "pumpkinGhost(only dao)"
  ],
  "run_bazzi_zombie": [
    "Run_bazzi_zombie",
    "run_bazzi_zombie"
  ],
  "run_cakebok": [
    "Run_cakebok",
    "run_cakebok"
  ],
  "run_cakechu": [
    "Run_cakechu",
    "run_cakechu"
  ],
  "run_cakehae": [
    "Run_cakehae",
    "run_cakehae"
  ],
  "run_cakejung": [
    "Run_cakejung",
    "run_cakejung"
  ],
  "run_cakepi": [
    "Run_cakepi",
    "run_cakepi"
  ],
  "run_damarhou": [
    "Run_damarhou",
    "run_damarhou"
  ],
  "run_dao_zombie": [
    "Run_dao_zombie",
    "run_dao_zombie"
  ],
  "run_dizini_zombie": [
    "Run_dizini_zombie",
    "run_dizini_zombie"
  ],
  "run_zombie_chinese": [
    "Run_zombie_chinese",
    "run_zombie_chinese"
  ],
  "“11”宝石（白色）": [
    "\"11\" Gemstone (White)",
    "\"11\" 보석(흰색)"
  ],
  "“11”宝石（红色）": [
    "\"11\" Gem (Red)",
    "\"11\" 보석(빨간색)"
  ],
  "“11”宝石（蓝色）": [
    "\"11\" Gemstone (Blue)",
    "\"11\" 보석(블루)"
  ],
  "“11”宝石（黑色）": [
    "\"11\" Gem (Black)",
    "\"11\" 보석(검은색)"
  ],
  "“中”宝石（白色）": [
    "\"Medium\" Gemstone (White)",
    "\"중간\" 보석(흰색)"
  ],
  "“中”宝石（红色）": [
    "\"Medium\" Gem (Red)",
    "\"중형\" 보석(빨간색)"
  ],
  "“中”宝石（蓝色）": [
    "\"Medium\" Gem (Blue)",
    "\"중간\" 보석(파란색)"
  ],
  "“中”宝石（黑色）": [
    "\"Medium\" Gemstone (Black)",
    "\"중간\" 보석(검은색)"
  ],
  "“任”宝石（白色）": [
    "\"Ren\" Gemstone (White)",
    "\"렌\" 원석(화이트)"
  ],
  "“任”宝石（红色）": [
    "\"Ren\" Gem (Red)",
    "\"렌\" 보석(레드)"
  ],
  "“任”宝石（蓝色）": [
    "\"Ren\" Gem (Blue)",
    "\"렌\" 보석(블루)"
  ],
  "“任”宝石（黑色）": [
    "\"Ren\" Gemstone (Black)",
    "\"렌\" 원석(블랙)"
  ],
  "“务”宝石（白色）": [
    "Duty Gem (White)",
    "임무 보석 (흰색)"
  ],
  "“务”宝石（红色）": [
    "\"Service\" Gemstone (Red)",
    "\"서비스\" 원석(빨간색)"
  ],
  "“务”宝石（蓝色）": [
    "\"Service\" Gemstone (Blue)",
    "\"서비스\" 원석(블루)"
  ],
  "“务”宝石（黑色）": [
    "Duty Gem (Black)",
    "임무 보석 (검정)"
  ],
  "“国”宝石（白色）": [
    "\"National\" Gemstone (White)",
    "\"내셔널\" 원석(화이트)"
  ],
  "“国”宝石（红色）": [
    "\"National\" Gemstone (Red)",
    "\"내셔널\" 원석(빨간색)"
  ],
  "“国”宝石（蓝色）": [
    "\"National\" Gemstone (Blue)",
    "\"내셔널\" 원석(블루)"
  ],
  "“国”宝石（黑色）": [
    "“National” Gemstone (Black)",
    "“내셔널” 젬스톤(블랙)"
  ],
  "“度”宝石（白色）": [
    "\"Double\" Gemstone (White)",
    "\"더블\" 보석(화이트)"
  ],
  "“度”宝石（红色）": [
    "\"degree\" gemstone (red)",
    "“도” 원석(빨간색)"
  ],
  "“度”宝石（蓝色）": [
    "\"Double\" Gemstone (Blue)",
    "\"더블\" 보석(블루)"
  ],
  "“度”宝石（黑色）": [
    "\"degree\" gemstone (black)",
    "“도” 원석(검정)"
  ],
  "“新”宝石（白色）": [
    "\"NEW\" GEM (WHITE)",
    "\"새\" 보석(흰색)"
  ],
  "“新”宝石（红色）": [
    "\"New\" Gem (Red)",
    "\"신규\" 보석(빨간색)"
  ],
  "“新”宝石（蓝色）": [
    "\"New\" Gem (Blue)",
    "\"신규\" 보석(파란색)"
  ],
  "“新”宝石（黑色）": [
    "\"NEW\" GEM (BLACK)",
    "\"새\" 보석(검은색)"
  ],
  "“永不放弃”气球": [
    "\"Never Give Up\" Balloon",
    "\"절대 포기하지 마세요\" 풍선"
  ],
  "“碟”宝石（白色）": [
    "\"Dish\" Gemstone (White)",
    "\"접시\" 보석(흰색)"
  ],
  "“碟”宝石（红色）": [
    "\"Dish\" Gem (Red)",
    "\"접시\" 보석(빨간색)"
  ],
  "“碟”宝石（蓝色）": [
    "\"Dish\" Gem (Blue)",
    "\"접시\" 보석(파란색)"
  ],
  "“碟”宝石（黑色）": [
    "\"Dish\" Gemstone (Black)",
    "\"접시\" 보석(검은색)"
  ],
  "“谍”宝石（白色）": [
    "\"Spy\" Gem (White)",
    "\"스파이\" 보석(흰색)"
  ],
  "“谍”宝石（红色）": [
    "\"Spy\" Gem (Red)",
    "\"스파이\" 보석(빨간색)"
  ],
  "“谍”宝石（蓝色）": [
    "\"Spy\" Gem (Blue)",
    "\"스파이\" 보석(파란색)"
  ],
  "“谍”宝石（黑色）": [
    "\"Spy\" Gem (Black)",
    "\"스파이\" 보석(검은색)"
  ],
  "“跑”宝石1（白色）": [
    "\"Run\" Gem 1 (White)",
    "\"Run\" 보석 1 (흰색)"
  ],
  "“跑”宝石1（红色）": [
    "\"Run\" Gem 1 (Red)",
    "\"Run\" 보석 1(빨간색)"
  ],
  "“跑”宝石1（蓝色）": [
    "\"Run\" Gem 1 (Blue)",
    "\"Run\" 보석 1(파란색)"
  ],
  "“跑”宝石1（黑色）": [
    "\"Run\" Gem 1 (Black)",
    "\"런\" 젬 1 (블랙)"
  ],
  "“跑”宝石2（白色）": [
    "\"Run\" Gem 2 (White)",
    "\"런\" 젬 2 (화이트)"
  ],
  "“跑”宝石2（红色）": [
    "\"Run\" Gem 2 (Red)",
    "\"Run\" 보석 2(빨간색)"
  ],
  "“跑”宝石2（蓝色）": [
    "\"Run\" Gem 2 (Blue)",
    "\"Run\" 보석 2 (파란색)"
  ],
  "“跑”宝石2（黑色）": [
    "\"Run\" Gem 2 (Black)",
    "\"런\" 젬 2 (블랙)"
  ],
  "♀/♂气球": [
    "♀/♂Balloon",
    "♀/♂풍선"
  ],
  "一号气球": [
    "Balloon No.1",
    "1호 풍선"
  ],
  "一号老伙计气球": [
    "Old guy No. 1 Balloon",
    "1번할아버지 풍선"
  ],
  "一周岁生日气球": [
    "1st Birthday Balloon",
    "첫 번째 생일 풍선"
  ],
  "一周年酬谢气球": [
    "1st Anniversary Reward Balloon",
    "1주년 보상 풍선"
  ],
  "一星宝珠": [
    "One Star Orb",
    "원스타 오브"
  ],
  "一枝梅": [
    "Iljimae",
    "일지매"
  ],
  "一百分气球": [
    "One hundred percent Balloon",
    "백퍼센트 풍선"
  ],
  "一路疾驰车牌": [
    "Speeding all the way with license plate",
    "번호판을 들고 과속"
  ],
  "丁": [
    "Ding",
    "딩"
  ],
  "七夕爱心盒": [
    "Chinese Valentine’s Day Love Box",
    "중국 발렌타인데이 러브박스"
  ],
  "七夕爱心礼盒": [
    "Chinese Valentine’s Day Love Gift Box",
    "중국 발렌타인 데이 사랑 선물 상자"
  ],
  "七夕螺钿盒": [
    "Chinese Valentine’s Day mother-of-pearl box",
    "중국 발렌타인데이 자개 상자"
  ],
  "七彩小鸡 9": [
    "Colorful Chick 9",
    "컬러풀 병아리 9"
  ],
  "七彩颜料盘气球": [
    "Colorful Paint Palette Balloon",
    "알록달록 물감쟁반 풍선"
  ],
  "七折优惠券": [
    "30% off coupon",
    "30% 할인 쿠폰"
  ],
  "万圣节僵尸宝宝气球": [
    "Halloween Zombie Bazzi Balloon",
    "할로윈 좀비배찌 풍선"
  ],
  "万圣节南瓜幽灵炫光": [
    "Halloween Pumpkin Ghost Aura",
    "할로윈 호박 유령 오라"
  ],
  "万圣节小屋背景": [
    "Halloween Room Background",
    "할로윈 마이룸 배경"
  ],
  "万圣节尖顶南瓜头饰": [
    "Halloween Spire Pumpkin Headband",
    "할로윈 뾰족 호박 머리띠"
  ],
  "万圣节棒棒糖手杖": [
    "Halloween Lollipop Cane",
    "할로윈 롤리팝 지팡이"
  ],
  "万圣节神秘箱": [
    "Halloween Mystery Box",
    "할로윈 미스터리 박스"
  ],
  "万圣节糖果": [
    "Halloween Candy",
    "할로윈 캔디"
  ],
  "万圣节蜜罐宝石": [
    "Halloween Honeypot Gem",
    "할로윈 허니팟 보석"
  ],
  "万圣节车手栏背景": [
    "Halloween Rider Slot Background",
    "할로윈라이더의 배경"
  ],
  "万圣节迷你僵尸宝宝": [
    "Halloween Mini Zombie Bazzi",
    "할로윈 미니 좀비 배찌"
  ],
  "万圣节飞碟皮肤卡": [
    "Halloween UFO Skin Card",
    "할로윈 UFO 스킨 카드"
  ],
  "万圣节鬼箱": [
    "Halloween Ghost Box",
    "할로윈 유령 상자"
  ],
  "万能钥匙": [
    "Master Key",
    "마스터키"
  ],
  "三叉戟 HT": [
    "Trident HT",
    "트라이던트 HT"
  ],
  "三号气球": [
    "Balloon No. 3",
    "3호 풍선"
  ],
  "三号老伙计气球": [
    "Old man No. 3 Balloon",
    "3번할아버지 풍선"
  ],
  "三周岁生日气球": [
    "3rd Birthday Balloon",
    "3번째 생일 풍선"
  ],
  "三国志小屋背景": [
    "Romance of the Three Kingdoms Room Background",
    "삼국지 마이룸 배경"
  ],
  "三好学生护目镜": [
    "Three Good Students Goggles",
    "세 명의 좋은 학생 고글"
  ],
  "三尾狐宠物": [
    "Three-tailed fox pet",
    "세꼬리 여우 애완동물"
  ],
  "三明治气球": [
    "Sandwich Balloon",
    "샌드위치 풍선"
  ],
  "三星 M618 PRO": [
    "Samsung M618 PRO",
    "삼성 M618 PRO"
  ],
  "三星 M618 手棒": [
    "Samsung M618 Stick",
    "삼성 M618 스틱"
  ],
  "三星 M618 气球": [
    "Samsung M618 Balloon",
    "삼성 M618 풍선"
  ],
  "三星 M618 车牌": [
    "Samsung M618 license plate",
    "삼성 M618 번호판"
  ],
  "三星M618 Pro S型": [
    "Samsung M618 Pro Model S",
    "삼성 M618 Pro 모델 S"
  ],
  "三星M618 Pro W型": [
    "Samsung M618 Pro W Type",
    "삼성 M618 Pro W 타입"
  ],
  "三星M618改装部件S式": [
    "Samsung M618 Modification Parts S Style",
    "삼성 M618 수정 부품 S 스타일"
  ],
  "三星M618改装部件W式": [
    "Samsung M618 Modification Parts W Type",
    "삼성 M618 개조 부품 W형"
  ],
  "三星宝珠": [
    "Samsung Orb",
    "삼성 오브"
  ],
  "三藏宝宝": [
    "Sanzo Bazzi",
    "산장배찌"
  ],
  "三角饭团头饰": [
    "Triangular Rice Ball Headband",
    "삼각 주먹밥 머리띠"
  ],
  "三角龙 9": [
    "Triceratops 9",
    "트리케라톱스 9"
  ],
  "上海888车牌": [
    "Shanghai 888 license plate",
    "상하이 888 번호판"
  ],
  "上海宝石": [
    "Shanghai Gem",
    "상하이 젬"
  ],
  "上等兵气球": [
    "Corporal Balloon",
    "상병 풍선"
  ],
  "不死鸟气球": [
    "Phoenix Balloon",
    "봉황 풍선"
  ],
  "不能说的秘密卡片": [
    "The secret card that cannot be told",
    "말할 수 없는 비밀카드"
  ],
  "专业挑战者卡片": [
    "Pro Challenger Card",
    "프로 챌린저 카드"
  ],
  "世界树宝石箱": [
    "Yggdrasil Gem Box",
    "이그드라실 보석 상자"
  ],
  "世界树树枝": [
    "World Tree Branch",
    "세계나무 가지"
  ],
  "世纪天成气球": [
    "Century Tiancheng Balloon",
    "세기천성 풍선"
  ],
  "丘比特之箭-暗": [
    "Cupid’s Arrow-Dark",
    "큐피드 애로우-다크"
  ],
  "丘比特爱心气球": [
    "Cupid Love Balloon",
    "큐피드의 사랑 풍선"
  ],
  "丘比特钥匙": [
    "Cupid Key",
    "큐피드 열쇠"
  ],
  "两栖潜水护目镜": [
    "Amphibious Diving Goggles",
    "수륙 양용 다이빙 고글"
  ],
  "丫丫": [
    "Yaya",
    "야야"
  ],
  "丫丫SR": [
    "Yaya SR",
    "야야SR"
  ],
  "丫丫头饰": [
    "Duckling Headband",
    "오리 머리띠"
  ],
  "丫丫手杖": [
    "Duckling Cane",
    "오리 지팡이"
  ],
  "丫丫气球": [
    "Duckling Balloon",
    "오리 풍선"
  ],
  "丫丫炫光": [
    "Duckling Aura",
    "오리 오라"
  ],
  "中国万岁": [
    "Long live China",
    "중국 만세"
  ],
  "中国主题气球": [
    "Chinese Theme Balloon",
    "중국 테마 풍선"
  ],
  "中国宝石": [
    "Chinese Gemstone",
    "중국 보석"
  ],
  "中国角色车牌": [
    "Chinese character license plate",
    "한자 번호판"
  ],
  "中式新娘帽": [
    "Chinese style bridal hat",
    "중국식 신부모자"
  ],
  "中式新郎帽": [
    "Chinese Groom’s Hat",
    "중국 신랑의 모자"
  ],
  "中秋": [
    "Mid-Autumn Festival",
    "중추절"
  ],
  "中秋剪纸印迹": [
    "Mid-Autumn Festival Paper-cut Skid Mark",
    "추석 종이 자르기 스키드 마크"
  ],
  "中秋印迹": [
    "Mid-Autumn Skid Mark",
    "추석스키드 마크"
  ],
  "中秋节车手栏背景": [
    "Mid-Autumn Festival Rider Slot Background",
    "추석라이더의 배경"
  ],
  "丰收守望": [
    "Harvest Watch",
    "수확 감시"
  ],
  "主题气球": [
    "Theme Balloon",
    "테마 풍선"
  ],
  "乌云头饰": [
    "Black Cloud Headband",
    "Dark Cloud 머리띠"
  ],
  "乐无限玩具盒": [
    "Happy Toy Box",
    "행복한 장난감 상자"
  ],
  "乐队指挥美美": [
    "Meimei, the band conductor",
    "밴드 지휘자메이메이"
  ],
  "乖乖女黑妞": [
    "Good girl Dizni",
    "착한여자 디지니"
  ],
  "乖乖熊": [
    "Goodbye Bear",
    "곰님 안녕"
  ],
  "九代概念摩托": [
    "9th generation concept motorcycle",
    "9세대 컨셉 오토바이"
  ],
  "九代概念摩托宝石": [
    "9th generation concept motorcycle gem",
    "9세대 컨셉 오토바이의 보석"
  ],
  "九代概念车": [
    "9th generation concept car",
    "9세대 컨셉카"
  ],
  "九尾狐": [
    "Nine-tailed Fox",
    "구미호"
  ],
  "书包头饰": [
    "Schoolbag Headband",
    "Schoolbag 머리띠"
  ],
  "书包气球": [
    "School Bag Balloon",
    "등학생가방 풍선"
  ],
  "书架头饰": [
    "Bookshelf Headband",
    "책장 머리띠"
  ],
  "二号气球": [
    "Balloon No. 2",
    "2호 풍선"
  ],
  "二号老伙计气球": [
    "Old man No. 2 Balloon",
    "2번 할아버지 풍선"
  ],
  "二周岁生日气球": [
    "Second Birthday Balloon",
    "둘째 생일 풍선"
  ],
  "二星宝珠": [
    "Two-star orb",
    "두성구"
  ],
  "云南888车牌": [
    "Yunnan 888 license plate",
    "운남 888 번호판"
  ],
  "云彩护目镜": [
    "Cloud Goggles",
    "구름 고글"
  ],
  "五仁月饼气球": [
    "Five Kernel Mooncake Balloon",
    "다섯개 월병 풍선"
  ],
  "五号气球": [
    "Balloon No. 5",
    "아니요. 5 풍선"
  ],
  "五号老伙计气球": [
    "Old guy No. 5 Balloon",
    "5번 할아버지 풍선"
  ],
  "五星宝珠": [
    "Five-star orb",
    "5성 구체"
  ],
  "五星宝石": [
    "Five-star gem",
    "별 5개 보석"
  ],
  "五色炫光": [
    "Five Colors Aura",
    "오색 오라"
  ],
  "亚尔夫海姆箱": [
    "Alfheim Box",
    "알프하임 상자"
  ],
  "亚瑟": [
    "Arthur",
    "아서"
  ],
  "亚瑟传说主题气球": [
    "Arthur Legend Theme Balloon",
    "아서Legend 테마 풍선"
  ],
  "亚瑟传说小屋背景": [
    "Arthur Legend Room Background",
    "아서 레전드 마이룸 배경"
  ],
  "亚瑟气球": [
    "Arthur Balloon",
    "아서 풍선"
  ],
  "亚瑟王": [
    "King Arthur",
    "아서왕"
  ],
  "亚瑟王气球": [
    "King Arthur Balloon",
    "아서왕 풍선"
  ],
  "亥伯龙神 X": [
    "Hyperon X",
    "하이페론 X"
  ],
  "京剧关羽": [
    "Peking Opera Guan Yu",
    "북경오페라관우"
  ],
  "京剧脸谱护目镜": [
    "Peking Opera Face Goggles",
    "북경 오페라 얼굴 화장 고글"
  ],
  "京剧脸谱气球": [
    "Peking Opera Face Balloon",
    "북경 오페라 얼굴 화장 풍선"
  ],
  "京剧脸谱贴花": [
    "Peking Opera Face Decal",
    "북경 오페라 얼굴 데칼"
  ],
  "亮银喷漆": [
    "Bright Silver Paint",
    "밝은 은색 페인트"
  ],
  "亮银染色剂": [
    "Bright Silver Dye",
    "밝은 은 염색약"
  ],
  "人参头饰": [
    "Ginseng Headband",
    "인삼 머리띠"
  ],
  "人宝石": [
    "Human Gem",
    "인간 보석"
  ],
  "人物属性卡": [
    "Character attribute card",
    "캐릭터 보너스 카드"
  ],
  "什锦糖果气球": [
    "Assorted Candy Balloon",
    "모듬사탕 풍선"
  ],
  "仙人掌头饰": [
    "Cactus Headband",
    "선인장 머리띠"
  ],
  "仙人掌气球": [
    "Cactus Balloon",
    "선인장 풍선"
  ],
  "仙女雯雯": [
    "Fairy Wenwen",
    "요정원원"
  ],
  "仙桃气球": [
    "Xiantao Balloon",
    "시안타오 풍선"
  ],
  "仙界四不像 迅": [
    "Celestial Sibuxiang XUN",
    "선계 사불상 XUN"
  ],
  "仙界桃子头饰": [
    "Xianjie Peach Headband",
    "선계 복숭아 머리띠"
  ],
  "仙界桃子气球": [
    "Fairy World Peach Balloon",
    "Xianjie 복숭아 풍선"
  ],
  "仲夏烟花": [
    "Midsummer Fireworks",
    "한여름 불꽃놀이"
  ],
  "任务礼盒": [
    "Mission Gift Box",
    "미션 선물 상자"
  ],
  "企太郎": [
    "Kitaro",
    "키타로"
  ],
  "企小帅": [
    "Handsome Penguin",
    "멋쟁이 펭귄"
  ],
  "企小帅气球": [
    "Handsome Penguin Balloon",
    "멋쟁이 풍선"
  ],
  "企小美": [
    "Pretty Penguin",
    "예쁜 펭귄"
  ],
  "企小美气球": [
    "Pretty Penguin Balloon",
    "예쁜 풍선"
  ],
  "企鹅气球": [
    "Penguin Balloon",
    "펭귄 풍선"
  ],
  "企鹅炫光": [
    "Penguin Aura",
    "펭귄 오라"
  ],
  "企鹅王国的宝藏小屋背景": [
    "Treasure of the Penguin Kingdom Room Background",
    "펭귄 왕국의 보물마이룸 배경"
  ],
  "企鹅王国的宝藏气球": [
    "Penguin Kingdom Treasure Balloon",
    "펭귄왕국의 보물 풍선"
  ],
  "企鹅羽毛": [
    "Penguin Feather",
    "펭귄 깃털"
  ],
  "企鹅脚印印迹": [
    "Penguin Footprints Skid Mark",
    "Penguin Footprints스키드 마크"
  ],
  "企鹅面具护目镜": [
    "Penguin Mask Goggles",
    "펭귄 부대 고글"
  ],
  "伊丽莎白": [
    "Elizabeth",
    "엘리자베스"
  ],
  "伊丽莎白气球": [
    "Elizabeth Balloon",
    "엘리자베스 풍선"
  ],
  "伊可爱": [
    "I cute",
    "귀여워"
  ],
  "伊可爱头饰": [
    "Yikeai Headband",
    "이커아이 머리띠"
  ],
  "伊可爱手杖": [
    "Yikeai Cane",
    "이커아이 지팡이"
  ],
  "伊可爱护目镜": [
    "Yikeai Goggles",
    "이커아이 고글"
  ],
  "伊可爱炫光": [
    "Yikeai Aura",
    "이커아이 오라"
  ],
  "众神之王气球": [
    "Balloon, King of the Gods",
    "신들의 왕 풍선"
  ],
  "优等生炫光": [
    "Cum Laude Aura",
    "우수학생 오라"
  ],
  "会员礼物盒": [
    "Member Gift Box",
    "회원 선물 상자"
  ],
  "传说中的帝王HT无限券": [
    "Legendary Emperor HT Unlimited Coupon",
    "전설의 황제 HT 무제한 쿠폰"
  ],
  "传说中的护目镜": [
    "The legendary Goggles",
    "전설의 고글"
  ],
  "传说气球": [
    "Legend Balloon",
    "전설의 풍선"
  ],
  "传说的舞狮宝石": [
    "Legendary Lion Dance Gem",
    "전설의 사자춤 보석"
  ],
  "传说的舞狮车": [
    "The legendary lion dance carriage",
    "전설의 사자춤 마차"
  ],
  "传说黄金蛋": [
    "Legendary Golden Egg",
    "전설의 황금알"
  ],
  "伦敦巴士气球": [
    "London Bus Balloon",
    "런던 버스 풍선"
  ],
  "伶俐的龙龙 V1": [
    "Smart Dragon V1",
    "스마트 드래곤 V1"
  ],
  "低音 X": [
    "Bass X",
    "베이스 X"
  ],
  "低音炮 V1": [
    "Subwoofer V1",
    "서브우퍼 V1"
  ],
  "佐拉博士护目镜": [
    "Dr. Zola Goggles",
    "졸라 박사 고글"
  ],
  "佐拉博士气球": [
    "Dr. Zola Balloon",
    "졸라 박사 풍선"
  ],
  "佐罗猫": [
    "Zorro Cat",
    "조로 고양이"
  ],
  "你好呀！车手卡片": [
    "Hello! driver card",
    "안녕하세요! 운전자 카드"
  ],
  "使者显示牌": [
    "Messenger Display Board",
    "메신저 디스플레이 보드"
  ],
  "侍应生奈琳": [
    "Waiter Narin",
    "웨이터나린"
  ],
  "侏罗纪印迹": [
    "Jurassic Skid Mark",
    "Jurassic 크롬드 마크"
  ],
  "侏罗纪小屋背景": [
    "Jurassic Room Background",
    "쥬라기 마이룸 배경"
  ],
  "侏罗纪手杖": [
    "Jurassic Cane",
    "쥐라기 지팡이"
  ],
  "侏罗纪护目镜": [
    "Jurassic Goggles",
    "쥬라기 고글"
  ],
  "侏罗纪气球": [
    "Jurassic Balloon",
    "쥬라기 풍선"
  ],
  "侏罗纪的召唤": [
    "Call of the Jurassic",
    "쥬라기의 부름"
  ],
  "侏罗纪绿色喷漆": [
    "Jurassic Green Paint",
    "쥬라기 그린 페인트"
  ],
  "侏罗纪绿色染色剂": [
    "Jurassic Green Dye",
    "Jurassic Green 염색약"
  ],
  "侏罗纪车牌": [
    "Jurassic license plate",
    "쥬라기 번호판"
  ],
  "侠客日影": [
    "Xia Ke Ilyeong",
    "샤케일영"
  ],
  "保暖连指手套头饰": [
    "Thermal Mittens Headband",
    "방한 벙어리장갑 머리띠"
  ],
  "信任凭证": [
    "Trust Credentials",
    "신뢰 자격 증명"
  ],
  "信天翁能量包头饰": [
    "Albatross Energy Pack Headband",
    "알바트로스 에너지팩 머리띠"
  ],
  "修长的鳗鱼": [
    "Slender eel",
    "가느다란 장어"
  ],
  "俱乐部助力箱": [
    "Club Booster Box",
    "클럽 부스터 상자"
  ],
  "假面舞会入场券": [
    "Masquerade Ticket",
    "가면무도회 티켓"
  ],
  "健身王皮蛋": [
    "Fitness King Dao",
    "피트니스왕다오"
  ],
  "健身王皮蛋的鸡胸肉": [
    "Chicken Breast from Fitness King Dao",
    "피트니스왕 다오의 닭가슴살"
  ],
  "傀儡炫光": [
    "Puppet Aura",
    "퍼펫 오라"
  ],
  "催眠护目镜": [
    "Hypnosis Goggles",
    "최면 고글"
  ],
  "像素代币": [
    "Pixel Token",
    "픽셀 토큰"
  ],
  "像素女巫扫帚 9": [
    "Pixel Witch Broom 9",
    "픽셀 마녀 빗자루 9"
  ],
  "像素宝宝": [
    "Pixel Bazzi",
    "픽셀배찌"
  ],
  "像素宝宝宝石": [
    "Pixel Bazzi Gem",
    "픽셀 배찌 보석"
  ],
  "像素宝宝气球": [
    "Pixel Bazzi Balloon",
    "pixel배찌 풍선"
  ],
  "像素宝石箱": [
    "Pixel Gem Box",
    "픽셀 보석 상자"
  ],
  "像素小乖": [
    "Pixel Uni",
    "pixel우니"
  ],
  "像素小屋": [
    "Pixel House",
    "픽셀 하우스"
  ],
  "像素小屋完整型": [
    "Pixel House Complete Type",
    "픽셀하우스 완성형"
  ],
  "像素扫把手杖": [
    "Pixel Broom Cane",
    "픽셀 빗자루 지팡이"
  ],
  "像素猫头鹰": [
    "Pixel Owl",
    "픽셀 올빼미"
  ],
  "像素疾影 9": [
    "Pixel Shadow 9",
    "픽셀 섀도우 9"
  ],
  "像素皮蛋": [
    "Pixel Dao",
    "픽셀다오"
  ],
  "像素皮蛋宝石": [
    "Pixel Dao Gem",
    "픽셀 다오젬"
  ],
  "像素皮蛋气球": [
    "Pixel Dao Balloon",
    "픽셀 다오 풍선"
  ],
  "像素积木": [
    "Pixel Building Blocks",
    "픽셀 빌딩 블록"
  ],
  "像素积木箱": [
    "Pixel Block Box",
    "픽셀 블록 박스"
  ],
  "像素竞速车 9": [
    "Pixel Racing Car 9",
    "픽셀 레이싱카 9"
  ],
  "像素蓝蓝": [
    "Pixel Marid",
    "픽셀 마리드"
  ],
  "像素蜜罐": [
    "Pixel Honeypot",
    "픽셀 허니팟"
  ],
  "像素道具车 9": [
    "Pixel Prop Car 9",
    "픽셀 소품 자동차 9"
  ],
  "像素酷币": [
    "Pixel K-Coin",
    "pixel K코인"
  ],
  "像素长颈鹿": [
    "Pixel Giraffe",
    "픽셀 기린"
  ],
  "像素预约礼盒": [
    "Pixel Reservation Gift Box",
    "픽셀 예약 선물 상자"
  ],
  "像素飞碟": [
    "Pixel Flying Saucer",
    "픽셀 비행접시"
  ],
  "像素魔方飞行宠物": [
    "Pixel Cube Flying Pet",
    "픽셀큐브 플라잉 펫"
  ],
  "像素鱼": [
    "Pixel Fish",
    "픽셀 피쉬"
  ],
  "像素黑妞": [
    "Pixel Dizni",
    "pixel디지니"
  ],
  "像素黑妞宝石": [
    "Pixel Dizni Gem",
    "픽셀 디지니 보석"
  ],
  "像素黑妞气球": [
    "Pixel Dizni Balloon",
    "pixel디지니 풍선"
  ],
  "像素齿轮": [
    "Pixel Gear",
    "픽셀 기어"
  ],
  "像素龟龟 9": [
    "Pixel Turtle 9",
    "픽셀 터틀 9"
  ],
  "僵尸小屋背景": [
    "Zombie Room Background",
    "좀비룸 마이 배경"
  ],
  "僵尸索菲": [
    "Zombie Sophie",
    "좀비 소피"
  ],
  "僵尸索菲气球": [
    "Zombie Sophie Balloon",
    "좀비 소피 풍선"
  ],
  "僵尸阿哥": [
    "Zombie Ago",
    "좀비아거"
  ],
  "僵尸阿哥 V1": [
    "Zombie Ago V1",
    "좀비아거 V1"
  ],
  "元宝气球": [
    "Gold Ingot Balloon",
    "금괴 풍선"
  ],
  "元宝炫光": [
    "Gold Ingot Aura",
    "금괴 오라"
  ],
  "元宵快乐头饰": [
    "Happy Lantern Festival Headband",
    "행복한 등불축제 머리띠"
  ],
  "元宵气球": [
    "Lantern Balloon",
    "등불축제 풍선"
  ],
  "元宵红灯笼气球": [
    "Lantern Festival Red Lantern Balloon",
    "등불축제 붉은 등불 풍선"
  ],
  "元宵红灯笼车牌": [
    "Lantern Festival red lantern license plate",
    "등불 축제 홍등 번호판"
  ],
  "充电电池气球": [
    "Rechargeable Battery Balloon",
    "충전식 배터리 풍선"
  ],
  "先驱者 V1": [
    "Pioneer V1",
    "파이오니어 V1"
  ],
  "先驱者 迅": [
    "Pioneer XUN",
    "선구자 XUN"
  ],
  "先驱者幸运宝石": [
    "Pioneer Lucky Gem",
    "선구자 행운의 보석"
  ],
  "先驱者幸运宝石气球": [
    "Pioneer Lucky Gem Balloon",
    "선구자 행운의 보석 풍선"
  ],
  "光": [
    "Light",
    "빛"
  ],
  "光明裁决者 V1": [
    "Judge of Light V1",
    "빛의 판사 V1"
  ],
  "光明骑士 9": [
    "Bright Knight 9",
    "광기사 9"
  ],
  "光明骑士 9（网吧）": [
    "Bright Knight 9 (Internet Cafe)",
    "광밍기사 9 (인터넷카페)"
  ],
  "光明骑士 V1": [
    "Bright Knight V1",
    "광기사 V1"
  ],
  "光明骑士 X": [
    "Light Knight X",
    "빛기사 X"
  ],
  "光明骑士 Z7": [
    "Bright Knight Z7",
    "빛기사 Z7"
  ],
  "光明骑士 迅": [
    "Knight of Light XUN",
    "광기사 XUN"
  ],
  "光明骑士Z7引擎": [
    "Bright Knight Z7 engine",
    "밝은 기사Z7 엔진"
  ],
  "光明骑士Z7车体": [
    "Guangming Knight Z7 body",
    "광밍기사Z7 본체"
  ],
  "光明骑士Z7车灯": [
    "Guangming Knight Z7 car light",
    "광밍기사Z7 자동차 조명"
  ],
  "光明骑士Z7轮胎": [
    "Bright Knight Z7 tires",
    "광밍기사Z7 타이어"
  ],
  "光明骑士幸运宝石": [
    "Bright Knight Lucky Gem",
    "밝은 기사행운의 보석"
  ],
  "光明骑士幸运宝石气球": [
    "Bright Knight Lucky Gem Balloon",
    "밝은 기사Lucky Gem 풍선"
  ],
  "光棍巧克力棒": [
    "Bachelor’s Chocolate Bar",
    "총각의 초콜릿 바"
  ],
  "光棍节头饰": [
    "Singles Day Headband",
    "Singles Day 머리띠"
  ],
  "光棍节气球": [
    "Singles Day Balloon",
    "광군절 풍선"
  ],
  "光棍节车牌": [
    "Singles Day License Plate",
    "광군제 번호판"
  ],
  "光棍节高级头饰": [
    "Singles Day Premium Headband",
    "광군제 고급 머리띠"
  ],
  "光棍节高级气球": [
    "Singles’ Day Premium Balloon",
    "광군제 프리미엄 풍선"
  ],
  "光棍节高级车牌": [
    "Singles Day Premium License Plate",
    "광군제 프리미엄 번호판"
  ],
  "光辉 HT": [
    "Glorious HT",
    "영광스러운 HT"
  ],
  "克洛诺斯 V1": [
    "Cronos V1",
    "크로노스 V1"
  ],
  "克洛诺斯 X": [
    "Chronos X",
    "크로노스 X"
  ],
  "克莉丝": [
    "Kris",
    "크리스"
  ],
  "克莉丝头饰": [
    "Kris Headband",
    "크리스 머리띠"
  ],
  "兔先生 9": [
    "Mr. Rabbit 9",
    "미스터. 토끼 9"
  ],
  "兔兔月饼": [
    "Rabbit Mooncake",
    "토끼 월병"
  ],
  "兔兔月饼气球": [
    "Rabbit Mooncake Balloon",
    "토끼 월병 풍선"
  ],
  "兔兔车": [
    "Rabbit car",
    "토끼 자동차"
  ],
  "兔女郎雯雯": [
    "Bunny Girl Wenwen",
    "Bunny Girl원원"
  ],
  "兔子玩偶气球": [
    "Bunny Doll Balloon",
    "토끼인형 풍선"
  ],
  "兔宝宝头饰": [
    "Rabbit Bazzi Headband",
    "Rabbit배찌 머리띠"
  ],
  "兔小姐 9": [
    "Miss Rabbit 9",
    "미스래빗 9"
  ],
  "兔脚印迹": [
    "Rabbit Foot Skid Mark",
    "Rabbit's Foot스키드 마크"
  ],
  "全息影像手杖": [
    "Hologram Cane",
    "홀로그램 지팡이"
  ],
  "全息影像护目镜": [
    "Hologram Goggles",
    "홀로그램 고글"
  ],
  "八代概念车": [
    "Eighth Generation Concept Car",
    "8세대 컨셉카"
  ],
  "八代概念车卡片": [
    "Eighth Generation Concept Car Card",
    "8세대 컨셉카 카드"
  ],
  "八代概念车气球": [
    "Eighth generation concept car Balloon",
    "8세대 컨셉카 풍선"
  ],
  "八卦宝石": [
    "Bagua Gem",
    "바구아 보석"
  ],
  "八卦幸运宝石": [
    "Bagua Lucky Gem",
    "바구아 럭키젬"
  ],
  "八卦幸运宝石气球": [
    "Balloon Lucky Gem",
    "팔괘 행운의 보석 풍선"
  ],
  "八卦阵 迅": [
    "Bagua Array XUN",
    "바구아 어레이 XUN"
  ],
  "六代概念车": [
    "Sixth generation concept car",
    "6세대 컨셉카"
  ],
  "六代概念车无限券": [
    "Unlimited coupons for sixth-generation concept cars",
    "6세대 컨셉카 무제한 쿠폰"
  ],
  "六号气球": [
    "Balloon No. 6",
    "아니요. 6 풍선"
  ],
  "兰月车手栏背景": [
    "Orchid Moon Rider Slot Background",
    "난초 달 라이더 슬롯 배경"
  ],
  "兰蛇 迅": [
    "Lan Snake XUN",
    "란 스네이크 XUN"
  ],
  "兰蛇印迹": [
    "Orchid Snake Skid Mark",
    "Orchid Snake스키드 마크"
  ],
  "兰蛇炫光": [
    "Orchid Snake Aura",
    "난초 뱀 오라"
  ],
  "关羽": [
    "Guan Yu",
    "관우"
  ],
  "关羽宝石": [
    "Guan Yu Gemstone",
    "관우 보석"
  ],
  "关羽气球": [
    "Guan Yu Balloon",
    "관우 풍선"
  ],
  "兴-表情气球": [
    "Excited Emote Balloon",
    "신남 이모티콘 풍선"
  ],
  "内蒙古888车牌": [
    "Inner Mongolia 888 license plate",
    "내몽골 888 번호판"
  ],
  "再来一次券": [
    "Encore Voucher",
    "앙코르 바우처"
  ],
  "军用卡片": [
    "Military Card",
    "군인 카드"
  ],
  "军用吉普车 9": [
    "Military Jeep 9",
    "군용 지프 9"
  ],
  "军用吉普车PRO": [
    "Military Jeep PRO",
    "군용 지프 PRO"
  ],
  "军用打折券": [
    "Military Discount Coupon",
    "군사 할인 쿠폰"
  ],
  "军用气球": [
    "Military Balloon",
    "군용 풍선"
  ],
  "军用盒": [
    "Military Box",
    "군사 상자"
  ],
  "军用雷达头饰": [
    "Military Radar Headband",
    "군용레이더 머리띠"
  ],
  "军装服饰": [
    "Military clothing",
    "군복"
  ],
  "军装皮蛋": [
    "Military Dao",
    "군복다오"
  ],
  "军装胖墩": [
    "Military Kephi",
    "군복케피"
  ],
  "冠军头饰": [
    "Champion Headband",
    "챔피언 머리띠"
  ],
  "冠军奖杯": [
    "Championship Trophy",
    "챔피언십 트로피"
  ],
  "冠军宝箱": [
    "Champion Chest",
    "챔피언 상자"
  ],
  "冠军权杖": [
    "Champion Scepter",
    "챔피언 셉터"
  ],
  "冠军气球": [
    "Champion Balloon",
    "챔피언 풍선"
  ],
  "冠军神杯": [
    "Champion Cup",
    "챔피언컵"
  ],
  "冠军赛精英气球": [
    "Championship Elite Balloon",
    "챔피언십 엘리트 풍선"
  ],
  "冠军魔力箱": [
    "Champion Magic Box",
    "챔피언 매직박스"
  ],
  "冰晶 9": [
    "Ice Crystal 9",
    "얼음 결정 9"
  ],
  "冰晶宝石": [
    "Ice Crystal Gem",
    "얼음 결정 보석"
  ],
  "冰晶彩蛋": [
    "Ice Crystal Egg",
    "얼음 결정 알"
  ],
  "冰晶护目镜": [
    "Ice Crystal Goggles",
    "아이스 크리스탈 고글"
  ],
  "冰晶碎片": [
    "Ice Crystal Shard",
    "얼음 결정 파편"
  ],
  "冰晶礼盒": [
    "Ice Crystal Gift Box",
    "얼음 결정 선물 상자"
  ],
  "冰晶飞宠": [
    "Ice Crystal Flying Pet",
    "얼음 결정 비행 애완동물"
  ],
  "冰橇 迅": [
    "Ice Sled XUN",
    "얼음썰매 XUN"
  ],
  "冰河主题气球": [
    "Glacier Theme Balloon",
    "Glacier 테마 풍선"
  ],
  "冰河赛道车牌": [
    "Glacier Speedway License Plate",
    "Glacier Speedway 번호판"
  ],
  "冰淇淋头饰": [
    "Ice Cream Headband",
    "Ice Cream 머리띠"
  ],
  "冰淇淋手杖": [
    "Ice Cream Cane",
    "아이스크림 지팡이"
  ],
  "冰淇淋气球": [
    "Ice Cream Balloon",
    "아이스크림 풍선"
  ],
  "冰淇淋雪柜9": [
    "Ice Cream Refrigerator 9",
    "아이스크림 냉장고 9"
  ],
  "冰点驯鹿车PRO": [
    "Ice Point Reindeer Car PRO",
    "아이스 포인트 순록 자동차 PRO"
  ],
  "冰爽西瓜头饰": [
    "Icy Watermelon Headband",
    "시원한 수박 머리띠"
  ],
  "冰爽西瓜气球": [
    "Icy Watermelon Balloon",
    "얼음 수박 풍선"
  ],
  "冰精灵头饰": [
    "Ice Elf Headband",
    "Ice Elf 머리띠"
  ],
  "冰精灵手杖": [
    "Ice Elf Cane",
    "얼음요정 지팡이"
  ],
  "冰精灵气球": [
    "Ice Elf Balloon",
    "얼음요정 풍선"
  ],
  "冰精灵茜茜": [
    "Ice Elf Cici",
    "얼음요정시시"
  ],
  "冰糖葫芦手杖": [
    "Candied haws Cane",
    "Candied Haws 지팡이"
  ],
  "冰蓝喷漆": [
    "Ice Blue Paint",
    "아이스 블루 페인트"
  ],
  "冰蓝染色剂": [
    "Ice Blue Dye",
    "아이스블루 염색약"
  ],
  "冰雪之杖": [
    "Wand of Ice and Snow",
    "얼음과 눈의 지팡이"
  ],
  "冰雪小屋背景": [
    "Ice and Snow Room Background",
    "얼음과 눈마이룸 배경"
  ],
  "冰雪屋 9": [
    "Ice House 9",
    "아이스 하우스 9"
  ],
  "冰雪屋气球": [
    "Ice House Balloon",
    "얼음집 풍선"
  ],
  "冲刺熊猫 HT+": [
    "Sprint Panda HT+",
    "스프린트 팬더 HT+"
  ],
  "冲浪护目镜": [
    "Surfing Goggles",
    "서프 고글"
  ],
  "冲浪板 V1": [
    "Surfboard V1",
    "서프보드 V1"
  ],
  "冲浪板头饰": [
    "Surfboard Headband",
    "서프보드 머리띠"
  ],
  "冲浪板气球": [
    "Surfboard Balloon",
    "서핑보드 풍선"
  ],
  "冲锋战士SR": [
    "Stormtrooper SR",
    "스톰트루퍼 SR"
  ],
  "冲锋战士SR勇士版": [
    "Storm Warrior SR Warrior Edition",
    "스톰 워리어 SR 워리어 에디션"
  ],
  "冲锋战士SR无限券": [
    "Storm Warrior SR unlimited coupons",
    "Storm Warrior SR 무제한 쿠폰"
  ],
  "冷冻金枪鱼手杖": [
    "Frozen Tuna Cane",
    "냉동 참치 지팡이"
  ],
  "凌凌": [
    "Lingling",
    "링링"
  ],
  "凌凌气球": [
    "Lingling Balloon",
    "링링 풍선"
  ],
  "凌凌的幸运宝石": [
    "Lingling’s Lucky Gem",
    "링링의 행운의 보석"
  ],
  "凌凌的幸运宝石气球": [
    "Lingling’s Lucky Gem Balloon",
    "링링의 행운의 보석 풍선"
  ],
  "凌凌粽子装": [
    "Lingling Zongzi Pack",
    "링링종지 팩"
  ],
  "凌凌蜜蜂装": [
    "Lingling Bee Outfit",
    "링링비 의상"
  ],
  "凤凰气球": [
    "Phoenix Balloon",
    "불사조 풍선"
  ],
  "凤凰羽头饰": [
    "Phoenix Feather Headband",
    "봉황 깃털 머리띠"
  ],
  "凤凰车PRO": [
    "Phoenix Car PRO",
    "피닉스 카 PRO"
  ],
  "凤凰车牌": [
    "Phoenix license plate",
    "피닉스 번호판"
  ],
  "凤梨酥礼盒": [
    "Pineapple Cake Gift Box",
    "파인애플 케이크 선물 상자"
  ],
  "凤翅紫金战袍": [
    "Phoenix Wings Purple Gold Jersey",
    "Phoenix Wings 퍼플 골드 저지"
  ],
  "凤蝶头饰": [
    "Papilly Headband",
    "호랑나비 머리띠"
  ],
  "凯": [
    "Kay",
    "케이"
  ],
  "凯拉": [
    "Keira",
    "키이라"
  ],
  "凯气球": [
    "Kai Balloon",
    "카이 풍선"
  ],
  "凯罗": [
    "Kairo",
    "카이로"
  ],
  "凯罗气球": [
    "Kairo Balloon",
    "카이로 풍선"
  ],
  "凯罗蓝喷漆": [
    "Kairo Blue Paint",
    "카이로블루 페인트"
  ],
  "凯罗蓝染色剂": [
    "Cairo Blue Dye",
    "카이로 블루 염색약"
  ],
  "凯蒂气球": [
    "Katie Balloon",
    "케이티 풍선"
  ],
  "凯龙 HT": [
    "Chiron HT",
    "치론 HT"
  ],
  "凶残的鲨鱼": [
    "The ferocious shark",
    "사나운 상어"
  ],
  "出租车经营卡": [
    "Taxi Business Card",
    "택시 명함"
  ],
  "刀刃车轮": [
    "Blade Wheel",
    "블레이드 휠"
  ],
  "刀剑主题头饰": [
    "Sword Theme Headband",
    "검 테마 머리띠"
  ],
  "刀剑主题小屋": [
    "Sword Theme Cabin",
    "검 테마 캐빈"
  ],
  "刀剑主题气球": [
    "Sword Theme Balloon",
    "검 테마 풍선"
  ],
  "刀剑大富翁金卡": [
    "Sword Monopoly Gold Card",
    "소드 모노폴리 골드 카드"
  ],
  "刀剑大富翁铜卡": [
    "Sword Monopoly Bronze Card",
    "소드 모노폴리 브론즈 카드"
  ],
  "刀剑大富翁银卡": [
    "Sword Monopoly Silver Card",
    "소드 모노폴리 실버 카드"
  ],
  "刀锋 9": [
    "Blade 9",
    "블레이드 9"
  ],
  "刀锋 HT": [
    "Blade HT",
    "블레이드 HT"
  ],
  "刀锋 V1": [
    "Blade V1",
    "블레이드 V1"
  ],
  "刀锋 X": [
    "Blade X",
    "블레이드 X"
  ],
  "刀锋 X卡片": [
    "Blade X Card",
    "블레이드 X 카드"
  ],
  "刀锋 Z7": [
    "Blade Z7",
    "블레이드 Z7"
  ],
  "刀锋SR": [
    "Blade SR",
    "블레이드 SR"
  ],
  "刀锋SR LE": [
    "Blade SR LE",
    "블레이드 SR LE"
  ],
  "切半西红柿头饰": [
    "Cut tomatoes in half Headband",
    "반쪽 토마토 머리띠"
  ],
  "列兵气球": [
    "Private Balloon",
    "이등병 풍선"
  ],
  "刘备": [
    "Liu Bei",
    "유비"
  ],
  "刘备 迅": [
    "Liu Bei XUN",
    "유비 XUN"
  ],
  "刘备气球": [
    "Liu Bei Balloon",
    "유비 풍선"
  ],
  "创世 9": [
    "Creation 9",
    "창작 9"
  ],
  "创世 9 自动版": [
    "Genesis 9 Automatic Edition",
    "창세기 9 자동판"
  ],
  "创世 迅": [
    "Creation XUN",
    "창작 XUN"
  ],
  "创可贴": [
    "Band-Aid",
    "반창고"
  ],
  "初次约定凭证": [
    "First appointment voucher",
    "첫번째 약속 바우처"
  ],
  "初级临时驾驶执照": [
    "Junior Provisional Driving License",
    "주니어 임시 운전 면허증"
  ],
  "初级车手气球": [
    "Junior Driver Balloon",
    "주니어 드라이버 풍선"
  ],
  "利维坦 V1": [
    "Leviathan V1",
    "레비아탄 V1"
  ],
  "刺客 9": [
    "Assassin 9",
    "어새신 9"
  ],
  "刺客 9（网吧）": [
    "Assassin 9 (Internet Cafe)",
    "어새신 9(인터넷 카페)"
  ],
  "剑客月熙": [
    "Swordsman Wolhui",
    "검객월희"
  ],
  "剑泣 9": [
    "Sword Cry 9",
    "소드 크라이 9"
  ],
  "剑泣 V1": [
    "Sword Cry V1",
    "소드 크라이 V1"
  ],
  "剑泣 X": [
    "Sword Cry X",
    "소드 크라이 X"
  ],
  "剑龙 9": [
    "Stegosaurus 9",
    "스테고사우루스 9"
  ],
  "剑龙 9 더미": [
    "Stegosaurus 9 Dummy",
    "스테고사우루스 9 더미"
  ],
  "剪": [
    "Cut",
    "컷"
  ],
  "剪刀头饰": [
    "Scissor Headband",
    "가위 머리띠"
  ],
  "剪刀宝石": [
    "Gem Scissors",
    "보석 가위"
  ],
  "剪刀气球": [
    "Scissor Balloon",
    "가위 풍선"
  ],
  "剪刀硬币": [
    "Scissor Coin",
    "가위 동전"
  ],
  "功能性道具礼盒": [
    "Functional Props Gift Box",
    "기능성 소품 선물 상자"
  ],
  "功能手杖": [
    "Function Cane",
    "함수 지팡이"
  ],
  "加农炮 9": [
    "Cannon 9",
    "캐논 9"
  ],
  "加农炮SR": [
    "Cannon SR",
    "캐논 SR"
  ],
  "加油鸭头饰": [
    "Come on Duck Headband",
    "어서 오리 머리띠"
  ],
  "加百列 X": [
    "Gabriel X",
    "가브리엘 X"
  ],
  "动物车自选券": [
    "Animal Cart Voucher",
    "동물 카트 이용권"
  ],
  "助威喇叭": [
    "Cheer Horn",
    "응원 나팔"
  ],
  "劳动节头饰": [
    "Labor Day Headband",
    "노동절 머리띠"
  ],
  "劳动节宝石": [
    "Labor Day Gem",
    "노동절 보석"
  ],
  "劳动节快乐气球": [
    "Happy Labor Day Balloon",
    "근로자의 날 풍선"
  ],
  "劳动节星星锤": [
    "Labor Day Star Hammer",
    "노동절 별해머"
  ],
  "劳动节气球": [
    "Labor Day Balloon",
    "노동절 풍선"
  ],
  "劳动节礼盒": [
    "Labor Day Gift Box",
    "노동절 선물 상자"
  ],
  "劳动节神秘箱": [
    "Labor Day Mystery Box",
    "노동절 미스터리 박스"
  ],
  "劳动节黄金礼盒": [
    "Labor Day Gold Gift Box",
    "노동절 금 선물 상자"
  ],
  "劳模皮蛋": [
    "Model Worker Dao",
    "모범 근로자 다오"
  ],
  "劳模皮蛋气球": [
    "Model Worker Dao Balloon",
    "모범 근로자 다오 풍선"
  ],
  "勇往直前的皮蛋": [
    "Fearless Dao",
    "용감하게 전진하는 다오"
  ],
  "勇往直前的皮蛋 Toons": [
    "Fearless Dao Toons",
    "용감하게 전진하는 다오 Toons"
  ],
  "勇往直前的皮蛋 X": [
    "Fearless Dao X",
    "용감하게 전진하는 다오 X"
  ],
  "勇往直前的皮蛋 X test": [
    "Fearless Dao X test",
    "용감하게 전진하는 다오 X test"
  ],
  "勇者竞速头饰": [
    "Brave Racing Headband",
    "용사의 레이싱 머리띠"
  ],
  "勇者竞速气球": [
    "Brave Racing Balloon",
    "Brave Racing 풍선"
  ],
  "勇者竞速车牌": [
    "Brave Racing License Plate",
    "브레이브 레이싱 번호판"
  ],
  "化宝石": [
    "Gemstone",
    "보석"
  ],
  "北京888车牌": [
    "Beijing 888 license plate",
    "베이징 888 번호판"
  ],
  "北京宝石": [
    "Beijing Gem",
    "베이징 보석"
  ],
  "北京现代悦动PRO": [
    "Beijing Hyundai Yuedong PRO",
    "베이징 현대 위에동 PRO"
  ],
  "北奥3人组气球": [
    "Beiao 3-person group Balloon",
    "보쿠 3인조 그룹 풍선"
  ],
  "北奥行星头饰": [
    "Northern Planet Headband",
    "노르테유 행성 머리띠"
  ],
  "北奥行星气球": [
    "Northeu Planet Balloon",
    "노르테유 행성 풍선"
  ],
  "北奥行星车牌": [
    "Beiao Planet License Plate",
    "Beiao Planet 번호판"
  ],
  "北奥车牌": [
    "Beiao license plate",
    "Beiao 번호판"
  ],
  "北极熊手杖": [
    "Polar Bear Cane",
    "북극곰 지팡이"
  ],
  "匹萨头饰": [
    "Pizza Headband",
    "피자 머리띠"
  ],
  "匹诺曹手杖": [
    "Pinocchio Cane",
    "피노키오 지팡이"
  ],
  "医生宝宝": [
    "Doctor Bazzi",
    "박사님 배찌"
  ],
  "千纸鹤气球": [
    "Thousand Paper Crane Balloon",
    "천종이학 풍선"
  ],
  "千足金金块": [
    "Thousand Pure Gold Nugget",
    "천금괴"
  ],
  "千里马幸运宝石": [
    "Qianlima Lucky Gem",
    "첸리마 행운의 보석"
  ],
  "千里马幸运宝石气球": [
    "Chollima Lucky Gem Balloon",
    "철리마 럭키젬 풍선"
  ],
  "升级宝石": [
    "Upgrade gems",
    "보석 업그레이드"
  ],
  "升起的太阳": [
    "The rising sun",
    "떠오르는 태양"
  ],
  "午夜蓝车手栏背景": [
    "Midnight Blue Rider Slot Background",
    "미드나잇 블루라이더의 배경"
  ],
  "半价优惠券": [
    "Half price coupon",
    "반값 쿠폰"
  ],
  "华丽太阳镜": [
    "Gorgeous Sunglasses",
    "화려한 선글라스"
  ],
  "华丽头饰": [
    "Gorgeous Headband",
    "화려한 머리띠"
  ],
  "华丽宝宝箱": [
    "Gorgeous Bazzi Box",
    "화려한 배찌 상자"
  ],
  "华丽宝宝纸片人": [
    "Gorgeous Bazzi Paper Man",
    "화려한 배찌페이퍼맨"
  ],
  "华丽宝石": [
    "Gorgeous gemstone",
    "화려한 보석"
  ],
  "华丽小乖": [
    "Glamorous Uni",
    "화려한 우니"
  ],
  "华丽手杖": [
    "Gorgeous Cane",
    "화려한 지팡이"
  ],
  "华丽摩丝气球": [
    "Gorgeous Mousse Balloon",
    "화려한 무스 풍선"
  ],
  "华丽熊猫纸片人": [
    "Gorgeous Panda Paper Man",
    "화려한 팬더 종이맨"
  ],
  "华丽皮蛋箱": [
    "Gorgeous Dao Box",
    "화려한 다오 상자"
  ],
  "华丽皮蛋纸片人": [
    "Glamorous Dao Paper Figure",
    "화려한 다오 종이 인형"
  ],
  "华丽礼盒": [
    "Gorgeous gift box",
    "화려한 선물 상자"
  ],
  "华丽茜茜纸片人": [
    "Gorgeous Cici Paper Man",
    "화려한 종이맨"
  ],
  "华丽蓝蓝": [
    "Glamorous Marid",
    "화려한 마리드"
  ],
  "华丽雯雯": [
    "Gorgeous Wenwen",
    "화려한원원"
  ],
  "华纳海姆箱": [
    "Warnerheim Box",
    "워너하임 박스"
  ],
  "卓越护目镜": [
    "Excellent Goggles",
    "Excellence 고글"
  ],
  "卓越车手气球": [
    "Excellent driver Balloon",
    "우수한 드라이버 풍선"
  ],
  "单片眼镜": [
    "Monocle",
    "모노클"
  ],
  "单身万岁头饰": [
    "Long Live Single Headband",
    "싱글 만세 머리띠"
  ],
  "单身头饰": [
    "Single Headband",
    "싱글 머리띠"
  ],
  "单身手杖": [
    "Single Cane",
    "싱글 지팡이"
  ],
  "单身激励手杖": [
    "Single Inspiration Cane",
    "싱글 인스피레이션 지팡이"
  ],
  "单身甜蜜棒头饰": [
    "Single Sweet Stick Headband",
    "싱글 달콤 스틱 머리띠"
  ],
  "单身茶杯气球": [
    "Single Teacup Balloon",
    "싱글 찻잔 풍선"
  ],
  "单身车牌": [
    "Single license plate",
    "단일 번호판"
  ],
  "南瓜头索菲": [
    "Sophie Pumpkin Head",
    "소피 호박 머리"
  ],
  "南瓜头索菲气球": [
    "Pumpkin Head Sophie Balloon",
    "호박머리 소피 풍선"
  ],
  "南瓜头饰": [
    "Pumpkin Headband",
    "호박 머리띠"
  ],
  "南瓜宝石": [
    "Pumpkin Gem",
    "호박 보석"
  ],
  "南瓜幽灵头饰": [
    "Pumpkin Ghost Headband",
    "호박귀신 머리띠"
  ],
  "南瓜灯头饰": [
    "Pumpkin Lantern Headband",
    "호박 등불 머리띠"
  ],
  "南瓜灯手杖": [
    "Pumpkin-O-Lantern Cane",
    "호박 등불 지팡이"
  ],
  "南瓜灯气球": [
    "Pumpkin Balloon",
    "호박등불 풍선"
  ],
  "南瓜灯礼盒": [
    "Pumpkin Lantern Gift Box",
    "호박등 선물상자"
  ],
  "南瓜灯藏宝箱": [
    "Pumpkin' Lantern Treasure Chest",
    "호박 등불 보물 상자"
  ],
  "南瓜灯车牌": [
    "Pumpkin lantern license plate",
    "호박등 번호판"
  ],
  "南瓜碎片": [
    "Pumpkin Pieces",
    "호박 조각"
  ],
  "南瓜糖果 V1": [
    "Pumpkin Candy V1",
    "호박사탕 V1"
  ],
  "南瓜糖果 V1卡片": [
    "Pumpkin Candy V1 Card",
    "호박사탕 V1 카드"
  ],
  "南瓜糖果 迅": [
    "Pumpkin Candy XUN",
    "호박사탕 XUN"
  ],
  "南瓜车 HT+": [
    "Pumpkin Car HT+",
    "호박차 HT+"
  ],
  "南瓜车 Z7+": [
    "Pumpkin Car Z7+",
    "호박자동차 Z7+"
  ],
  "南瓜车SR": [
    "Pumpkin Car SR",
    "호박차 SR"
  ],
  "南瓜魔女头饰": [
    "Pumpkin Witch Headband",
    "호박마녀 머리띠"
  ],
  "南瓜魔女手杖": [
    "Pumpkin Witch Cane",
    "호박마녀 지팡이"
  ],
  "南瓜魔女气球": [
    "Pumpkin Witch Balloon",
    "호박마녀 풍선"
  ],
  "博学眼镜": [
    "Erudite Glasses",
    "학구적인 안경"
  ],
  "博派头饰": [
    "Autobot Headband",
    "오토봇 머리띠"
  ],
  "博派手杖": [
    "Autobot Cane",
    "오토봇 지팡이"
  ],
  "博派气球": [
    "Autobot Balloon",
    "오토봇 풍선"
  ],
  "博派的实力": [
    "The strength of the Autobots",
    "오토봇의 힘"
  ],
  "博特 9": [
    "Bot 9",
    "봇 9"
  ],
  "博特 HT": [
    "Bot HT",
    "봇 HT"
  ],
  "博特 X": [
    "Bot X",
    "봇 X"
  ],
  "博特 X卡片": [
    "Bot X Card",
    "봇 X 카드"
  ],
  "博特 Z7+": [
    "Bot Z7+",
    "봇 Z7+"
  ],
  "博特 Z7+ SE": [
    "Bot Z7+ SE",
    "봇 Z7+ SE"
  ],
  "博特 Z7+豪华版": [
    "Bote Z7+ Deluxe Edition",
    "Bote Z7+ 디럭스 에디션"
  ],
  "博特Z7+无限券": [
    "Bot Z7+ Unlimited Coupon",
    "Bot Z7+ 무제한 쿠폰"
  ],
  "博特Z7+豪华版无限券": [
    "Bote Z7+ Deluxe Edition Unlimited Coupons",
    "Bote Z7+ 디럭스 에디션 무제한 쿠폰"
  ],
  "占卜宝石-0": [
    "Divination Gem-0",
    "점술보석-0"
  ],
  "占卜宝石-1": [
    "Divination Gem-1",
    "점술보석-1"
  ],
  "占卜宝石-2": [
    "Divination Gem-2",
    "점술보석-2"
  ],
  "占卜宝石-7": [
    "Divination Gem-7",
    "점술보석-7"
  ],
  "占卜宝石-发": [
    "Divination Gem-Fa",
    "점술보석파"
  ],
  "占卜宝石-喜": [
    "Divination Gem-Happiness",
    "점 보석-행복"
  ],
  "占卜宝石-恭": [
    "Divination Gem-Gong",
    "점술공"
  ],
  "占卜宝石-财": [
    "Divination Gem-Wealth",
    "점술 보석부"
  ],
  "占卜箱": [
    "Divination box",
    "점술 상자"
  ],
  "卡": [
    "Card",
    "카드"
  ],
  "卡丁车世界头饰": [
    "Kart World Headband",
    "카트세계 머리띠"
  ],
  "卡丁车世界手杖": [
    "Kart World Cane",
    "카트세계 지팡이"
  ],
  "卡丁车世界气球": [
    "Kart World Balloon",
    "카트세계 풍선"
  ],
  "卡丁车书包": [
    "Kart School Bag",
    "카트스쿨백"
  ],
  "卡丁车可乐": [
    "Kart Cola",
    "카트콜라"
  ],
  "卡丁车可乐扳手": [
    "Kart Coke Wrench",
    "카트콜라 렌치"
  ],
  "卡其色喷漆": [
    "Khaki Paint",
    "카키 페인트"
  ],
  "卡其色染色剂": [
    "Khaki Dye",
    "카키 염색약"
  ],
  "卡农 V1": [
    "Canon V1",
    "캐논 V1"
  ],
  "卡啾": [
    "Click",
    "클릭"
  ],
  "卡啾-朱雀": [
    "Kajiu-Suzaku",
    "카지우-스자쿠"
  ],
  "卡啾-玄武": [
    "Kajiu-Xuanwu",
    "카지우 쉬안우"
  ],
  "卡啾-白虎": [
    "Kajiu-White Tiger",
    "카지우-백호"
  ],
  "卡啾-青龙": [
    "Kajiu-Qinglong",
    "카지우-칭롱"
  ],
  "卡啾-麒麟": [
    "Kajiu-Qilin",
    "카드기린"
  ],
  "卡尔手杖": [
    "Carl Cane",
    "칼 지팡이"
  ],
  "卡帕": [
    "Kappa",
    "카파"
  ],
  "卡洛儿": [
    "Carol",
    "캐롤"
  ],
  "卡洛儿宝石": [
    "Carol Gem",
    "캐롤 보석"
  ],
  "卡米拉": [
    "Camilla",
    "카밀라"
  ],
  "卡米拉头饰": [
    "Camilla Headband",
    "카밀라 머리띠"
  ],
  "卡米拉气球": [
    "Camilla Balloon",
    "카밀라 풍선"
  ],
  "卡米拉阵营宝石": [
    "Camilla Faction Gem",
    "카밀라 진영 보석"
  ],
  "卡美洛传说箱": [
    "Camelot Legend Box",
    "카멜롯 전설 상자"
  ],
  "卡美洛士兵": [
    "Camelot Soldier",
    "카멜롯 병사"
  ],
  "卡美洛士兵宠物": [
    "Camelot Soldier Pet",
    "카멜롯 군인 펫"
  ],
  "卡美洛战盔": [
    "Camelot Helm",
    "카멜롯 투구"
  ],
  "卡美洛旗帜头饰": [
    "Camelot Flag Headband",
    "카멜롯의 깃발 머리띠"
  ],
  "卡美洛旗帜气球": [
    "Camelot Flag Balloon",
    "카멜롯의 깃발 풍선"
  ],
  "卡美洛炫光": [
    "Camelot Aura",
    "카멜로 오라"
  ],
  "卡美洛红色喷漆": [
    "Camelot Red Paint",
    "카멜롯 레드 페인트"
  ],
  "卡美洛红色染色剂": [
    "Camelot Red Dye",
    "카멜롯 레드 염색약"
  ],
  "卡诺": [
    "Kano",
    "카노"
  ],
  "卡诺头饰": [
    "Kano Headband",
    "카노 머리띠"
  ],
  "卡诺气球": [
    "Kano Balloon",
    "카노 풍선"
  ],
  "危险地区快速出租车 V1": [
    "Dangerous Area Express Taxi V1",
    "위험지역 고속택시 V1"
  ],
  "危险地区快速出租车 迅": [
    "Danger Zone Express Taxi XUN",
    "위험지대 급행 택시 XUN"
  ],
  "卷筒纸": [
    "Web",
    "웹"
  ],
  "卷筒纸气球": [
    "Web Balloon",
    "웹 풍선"
  ],
  "压岁钱": [
    "New Year’s money",
    "새해의 돈"
  ],
  "原始扫帚": [
    "Original Broom",
    "오리지널 빗자루"
  ],
  "厨师长宝宝": [
    "Chef Bazzi",
    "배찌 셰프"
  ],
  "厨师长胖墩": [
    "Chef Kephi",
    "케피 셰프"
  ],
  "厨房秤气球": [
    "Kitchen Scale Balloon",
    "주방저울 풍선"
  ],
  "叉子头饰": [
    "Fork Headband",
    "포크 머리띠"
  ],
  "友情礼物盒": [
    "Friendship gift box",
    "우정선물상자"
  ],
  "友谊护目镜": [
    "Friendship Goggles",
    "우정 고글"
  ],
  "双人组队特别礼盒": [
    "Special gift box for two-person team",
    "2인팀을 위한 특별한 선물상자"
  ],
  "双倍经验卡": [
    "Double experience card",
    "경험치 카드 2배"
  ],
  "双倍金币卡": [
    "Double Lucci Card",
    "더블 루찌카드"
  ],
  "双十一头饰": [
    "Double Eleven Headband",
    "더블 일레븐 머리띠"
  ],
  "双子座小乖": [
    "Gemini Uni",
    "제미니우니"
  ],
  "双子座小乖气球": [
    "Gemini Uni Balloon",
    "Gemini우니 풍선"
  ],
  "双子座气球": [
    "Gemini Balloon",
    "쌍둥이자리 풍선"
  ],
  "双子星头饰": [
    "Gemini Headband",
    "쌍둥이 별 머리띠"
  ],
  "双层蛋筒手杖": [
    "Double-layered cone Cane",
    "더블 레이어 콘 홀더"
  ],
  "双筒护目镜": [
    "Binocular Goggles",
    "더블 배럴 고글"
  ],
  "双重保护扳手": [
    "Double Protection Wrench",
    "이중 보호 렌치"
  ],
  "双鱼座宝宝": [
    "Pisces Bazzi",
    "물고기배찌"
  ],
  "双鱼座宝宝气球": [
    "Pisces Bazzi Balloon",
    "Pisces배찌 풍선"
  ],
  "双鱼座气球": [
    "Pisces Balloon",
    "물고기자리 풍선"
  ],
  "双鱼座炫光": [
    "Pisces Aura",
    "물고기자리 오라"
  ],
  "反恐气球": [
    "Anti-Terrorist Balloon",
    "대테러 풍선"
  ],
  "发宝石": [
    "Fa Gemstone",
    "파 원석"
  ],
  "受伤的森林之王 HT+": [
    "The Injured King of the Forest HT+",
    "부상당한 숲의 왕 HT+"
  ],
  "受伤的森林之王-R": [
    "The Injured King of the Forest-R",
    "부상당한 숲의 왕-R"
  ],
  "变形金刚宝石": [
    "Transformers Gem",
    "트랜스포머 젬"
  ],
  "变形金刚小屋背景": [
    "Transformers Room Background",
    "트랜스포머 마이룸 배경"
  ],
  "变形金刚气球": [
    "Transformers Balloon",
    "트랜스포머 풍선"
  ],
  "变形金刚能源": [
    "Transformers Energy",
    "트랜스포머 에너지"
  ],
  "变形金刚金卡": [
    "Transformers Gold Card",
    "트랜스포머 골드 카드"
  ],
  "变形金刚铜卡": [
    "Transformers Bronze Card",
    "트랜스포머 브론즈 카드"
  ],
  "变形金刚银卡": [
    "Transformers Silver Card",
    "트랜스포머 실버 카드"
  ],
  "变形齿轮": [
    "Deformed gear",
    "변형된 기어"
  ],
  "变色龙气球": [
    "Chameleon Balloon",
    "카멜레온 풍선"
  ],
  "变身宝宝气球": [
    "Transform into Bazzi Balloon",
    "변신 배찌 풍선"
  ],
  "口红宝石": [
    "Lipstick Gem",
    "립스틱 보석"
  ],
  "口红手杖": [
    "Lipstick Cane",
    "립스틱 지팡이"
  ],
  "古代君主": [
    "Ancient Monarch",
    "고대 군주"
  ],
  "古代君主气球": [
    "Ancient Monarch Balloon",
    "고대 군주 풍선"
  ],
  "古代轿车 V1": [
    "Ancient car V1",
    "고대 자동차 V1"
  ],
  "古灵精怪的蓝蓝": [
    "The quirky Marid",
    "기발한 마리드"
  ],
  "古灵精怪的蓝蓝 Toons": [
    "Quirky Marid Toons",
    "기발한 마리드 툰즈"
  ],
  "古灵精怪的蓝蓝 X": [
    "The quirky Marid X",
    "기발한 마리드 X"
  ],
  "古灵精怪的蓝蓝 X test": [
    "The quirky Marid X test",
    "기발한 마리드 X 테스트"
  ],
  "古老望远镜": [
    "Ancient Telescope",
    "고대 망원경"
  ],
  "古迹探险金卡": [
    "Heritage Adventure Gold Card",
    "헤리티지 어드벤처 골드 카드"
  ],
  "古迹探险金质气球": [
    "Historic Adventure Gold Balloon",
    "사적지 모험 골드 풍선"
  ],
  "古迹探险铜卡": [
    "Historic Site Adventure Bronze Card",
    "역사적 장소 모험 브론즈 카드"
  ],
  "古迹探险铜质气球": [
    "Historic Adventure Bronze Balloon",
    "역사적 장소 모험 구리 풍선"
  ],
  "古迹探险银卡": [
    "Heritage Adventure Silver Card",
    "헤리티지 어드벤처 실버 카드"
  ],
  "古迹探险银质气球": [
    "Heritage Adventure Silver Balloon",
    "역사적 장소 모험 실버 풍선"
  ],
  "召唤车辆神药": [
    "Summon vehicle elixir",
    "차량 비약 소환"
  ],
  "召灵符护目镜": [
    "Summoning Talisman Goggles",
    "소환 부적 고글"
  ],
  "召灵符气球": [
    "Summoning Talisman Balloon",
    "소환 부적 풍선"
  ],
  "可乐棒棒糖": [
    "Cola Lollipop",
    "콜라 롤리팝"
  ],
  "可口的粽子箱": [
    "Delicious rice dumpling box",
    "맛있는 쌀만두박스"
  ],
  "可口青团": [
    "Keke Qingtuan",
    "케케 칭투안"
  ],
  "可口青团气球": [
    "Coca-Cola Balloon",
    "커커칭투안 풍선"
  ],
  "可可色喷漆": [
    "Cocoa Paint",
    "코코아컬러 페인트"
  ],
  "可可色染色剂": [
    "Cocoa Dye",
    "코코아 염색약"
  ],
  "可爱多气球": [
    "So cute Balloon",
    "너무 귀여운 풍선"
  ],
  "可爱小猫气球": [
    "Cute Kitten Balloon",
    "귀여운 새끼 고양이 풍선"
  ],
  "可爱的熊猫护目镜": [
    "Cute Panda Goggles",
    "귀여운 팬더 고글"
  ],
  "可爱眼镜护目镜": [
    "Cute Glasses Goggles",
    "귀여운 안경 고글"
  ],
  "可爱粽子头饰": [
    "Cute Zongzi Headband",
    "귀여운 쌀만두"
  ],
  "可疑的冰淇淋箱子": [
    "Suspicious ice cream box",
    "수상한 아이스크림 상자"
  ],
  "叶绿色喷漆": [
    "Leaf Green Paint",
    "잎 녹색 페인트"
  ],
  "叶绿色染色剂": [
    "Leaf Green Dye",
    "잎녹색 염색약"
  ],
  "司仪小乖": [
    "Master of Ceremony Uni",
    "사회자우니"
  ],
  "合区纪念头饰": [
    "He District Memorial Headband",
    "허구기념 머리띠"
  ],
  "合唱青蛙气球": [
    "Chorus Frog Balloon",
    "코러스 개구리 풍선"
  ],
  "合成 A0": [
    "Synthesis A0",
    "합성 A0"
  ],
  "合成 A1": [
    "Synthesis A1",
    "합성 A1"
  ],
  "合成 A2": [
    "Synthesis A2",
    "합성 A2"
  ],
  "合成 A3": [
    "Synthetic A3",
    "합성 A3"
  ],
  "合成 B0": [
    "Synthetic B0",
    "합성 B0"
  ],
  "合成 B1": [
    "Synthesis B1",
    "합성B1"
  ],
  "合成 B2": [
    "Synthetic B2",
    "합성B2"
  ],
  "合成 B3": [
    "Synthetic B3",
    "합성 B3"
  ],
  "合成 C0": [
    "Synthesis C0",
    "합성 C0"
  ],
  "合成 C1": [
    "Synthesis C1",
    "합성 C1"
  ],
  "合成 C2": [
    "Synthesis C2",
    "합성 C2"
  ],
  "合成 C3": [
    "Synthesis C3",
    "합성 C3"
  ],
  "合成 D0": [
    "Synthetic D0",
    "합성 D0"
  ],
  "合成 D1": [
    "Synthetic D1",
    "합성 D1"
  ],
  "合成 D2": [
    "Synthetic D2",
    "합성 D2"
  ],
  "合成 D3": [
    "Synthetic D3",
    "합성 D3"
  ],
  "合成 S0": [
    "Synthesis S0",
    "합성 S0"
  ],
  "合成 S1": [
    "Synthesis S1",
    "합성 S1"
  ],
  "合成 S2": [
    "Synthesis S2",
    "합성 S2"
  ],
  "合成 S3": [
    "Synthesis S3",
    "합성 S3"
  ],
  "合成event": [
    "Synthetic event",
    "합성 이벤트"
  ],
  "合成保护锁": [
    "Synthetic protection lock",
    "합성 보호 잠금 장치"
  ],
  "合金 9": [
    "Solid 9",
    "솔리드 9"
  ],
  "合金 9 Black": [
    "Solid 9 Black",
    "솔리드 9 블랙"
  ],
  "合金 C1": [
    "Solid C1",
    "솔리드 C1"
  ],
  "合金 E2": [
    "Solid E2",
    "솔리드 E2"
  ],
  "合金 G3": [
    "Solid G3",
    "솔리드 G3"
  ],
  "合金 HT": [
    "Solid HT",
    "솔리드 HT"
  ],
  "合金 HT+": [
    "Solid HT+",
    "솔리드 HT+"
  ],
  "合金 HT+ B": [
    "Solid HT+ B",
    "솔리드 HT+ B"
  ],
  "合金 HT+ S": [
    "Solid HT+ S",
    "솔리드 HT+ S"
  ],
  "合金 HT+C White": [
    "Solid HT+C White",
    "솔리드 HT+C 화이트"
  ],
  "合金 HT-S": [
    "Solid HT-S",
    "솔리드 HT-S"
  ],
  "合金 PRO": [
    "Solid PRO",
    "솔리드 PRO"
  ],
  "合金 R4": [
    "Solid R4",
    "솔리드 R4"
  ],
  "合金 SRX V1": [
    "Solid SRX V1",
    "솔리드 SRX V1"
  ],
  "合金 SRX V1卡片": [
    "Solid SRX V1 Card",
    "솔리드 SRX V1 카드"
  ],
  "合金 V1": [
    "Solid V1",
    "솔리드 V1"
  ],
  "合金 V1卡片": [
    "Solid V1 Card",
    "솔리드 V1 카드"
  ],
  "合金 X": [
    "Solid X",
    "솔리드 X"
  ],
  "合金 X头饰": [
    "Solid X Headband",
    "솔리드 X 머리띠"
  ],
  "合金 X手杖": [
    "Solid X Cane",
    "솔리드 X 지팡이"
  ],
  "合金 X气球": [
    "Solid X Balloon",
    "솔리드 X 풍선"
  ],
  "合金 X炫光": [
    "Solid X Aura",
    "솔리드 X 오라"
  ],
  "合金 X箱": [
    "Solid X Box",
    "솔리드 X 박스"
  ],
  "合金 Z7": [
    "Solid Z7",
    "솔리드 Z7"
  ],
  "合金 Z7+ B": [
    "Solid Z7+ B",
    "솔리드 Z7+ B"
  ],
  "合金 Z7-K": [
    "Solid Z7-K",
    "솔리드 Z7-K"
  ],
  "合金 Z7-K无限券": [
    "Solid Z7-K unlimited coupons",
    "솔리드 Z7-K 무제한 쿠폰"
  ],
  "合金 迅": [
    "Solid XUN",
    "솔리드 XUN"
  ],
  "合金 迅箱": [
    "Solid XUN Box",
    "솔리드 XUN 박스"
  ],
  "合金HT+Black-B": [
    "Solid HT+Black-B",
    "솔리드HT+블랙-B"
  ],
  "合金HT+Black-H": [
    "Solid HT+Black-H",
    "솔리드HT+블랙-H"
  ],
  "合金HT+Black-S": [
    "Solid HT+Black-S",
    "솔리드HT+Black-S"
  ],
  "合金Pro 限定版": [
    "Solid Pro Limited Edition",
    "솔리드프로 한정판"
  ],
  "合金SR": [
    "Solid SR",
    "솔리드SR"
  ],
  "合金SR无限券": [
    "Solid SR unlimited coupons",
    "솔리드SR 무제한 쿠폰"
  ],
  "合金Z7无限券": [
    "Solid Z7 unlimited coupons",
    "솔리드Z7 무제한 쿠폰"
  ],
  "合金礼盒": [
    "Solid Gift Box",
    "솔리드선물 상자"
  ],
  "吉他头饰": [
    "Guitar Headband",
    "기타 머리띠"
  ],
  "吉林888车牌": [
    "Jilin 888 license plate",
    "길림 888 번호판"
  ],
  "吉甘蒂斯 V1": [
    "Gigantis V1",
    "기간티스 V1"
  ],
  "吉祥白虎": [
    "Auspicious White Tiger",
    "상서로운 백호"
  ],
  "吉祥硬币": [
    "Lucky Coin",
    "럭키 코인"
  ],
  "吉米": [
    "Mobi",
    "모비"
  ],
  "吉米的幸运宝石": [
    "Mobi’s Lucky Gem",
    "모비의 행운의 보석"
  ],
  "吉米的幸运宝石气球": [
    "Mobi's Lucky Gem Balloon",
    "모비의 행운 보석 풍선"
  ],
  "名品包气球": [
    "Designer bag Balloon",
    "디자인된 가방 풍선"
  ],
  "名品应征券": [
    "Famous product application coupon",
    "명품 응모쿠폰"
  ],
  "名品钱包头饰": [
    "Designed Wallet Headband",
    "명품 지갑 머리띠"
  ],
  "后羿弓气球": [
    "Houyi Bow Balloon",
    "허우이공 풍선"
  ],
  "吐司气球": [
    "Toast Balloon",
    "토스트 풍선"
  ],
  "向日葵": [
    "Sunflower",
    "해바라기"
  ],
  "向日葵护目镜": [
    "Sunflower Goggles",
    "해바라기 고글"
  ],
  "吕布": [
    "Lu Bu",
    "여포"
  ],
  "吕布宝石": [
    "Lu Bu Gem",
    "여포 보석"
  ],
  "吕布气球": [
    "Lu Bu Balloon",
    "여포 풍선"
  ],
  "吕布翎子头饰": [
    "Lu Bu's Plume Headband",
    "여포 깃털 머리띠"
  ],
  "君主宝石": [
    "Monarch Gem",
    "모나크 젬"
  ],
  "君主盒": [
    "Monarch Box",
    "모나크 박스"
  ],
  "启程加速箱": [
    "Start accelerator box",
    "가속기 상자 시작"
  ],
  "吵闹": [
    "Noisy",
    "시끄러워요"
  ],
  "吵闹 더미": [
    "Noise Dummy",
    "노이즈 더미"
  ],
  "吵闹头饰": [
    "Noisy Headband",
    "시끄러운 머리띠"
  ],
  "吵闹小强": [
    "Noisy Mos",
    "시끄러운 모스"
  ],
  "吵闹气球": [
    "Noisy Balloon",
    "시끄러운 풍선"
  ],
  "呆萌宝宝": [
    "Cute Bazzi",
    "귀여운 배찌"
  ],
  "呆萌狗 9": [
    "Cute Dog 9",
    "귀여운 강아지 9"
  ],
  "告白的礼物盒": [
    "Confession gift box",
    "고백 선물 상자"
  ],
  "周亚军气球": [
    "Zhou Runner-up Balloon",
    "저우야준 풍선"
  ],
  "周亚军车牌": [
    "Zhou Yajun’s license plate",
    "저우야준의 번호판"
  ],
  "周冠军气球": [
    "Weekly Champion Balloon",
    "주간챔피언 풍선"
  ],
  "周冠军车牌": [
    "Weekly Champion License Plate",
    "주간 챔피언 번호판"
  ],
  "周季军气球": [
    "Balloon, the third runner-up of the week",
    "저우지준 풍선"
  ],
  "周季军车牌": [
    "Zhou Jijun’s license plate",
    "저우지준의 번호판"
  ],
  "周年纪念气球": [
    "Anniversary Balloon",
    "기념일 풍선"
  ],
  "呱呱头饰": [
    "Froggy Headband",
    "개구리 머리띠"
  ],
  "呱呱气球": [
    "Froggy Balloon",
    "개구리 풍선"
  ],
  "咕咕鸡 9": [
    "Cuckoo Chicken 9",
    "뻐꾸기치킨 9"
  ],
  "咕咕鸡 V1": [
    "Cuckoo Chicken V1",
    "뻐꾸기 치킨 V1"
  ],
  "咕咕鸡 迅": [
    "Cuckoo Chicken XUN",
    "뻐꾸기 XUN"
  ],
  "咕咕鸡气球": [
    "Cuckoo Chicken Balloon",
    "구구치킨 풍선"
  ],
  "咕咕鸡炫光": [
    "Cuckoo Chicken Aura",
    "구구치킨 오라"
  ],
  "咕噜咕噜 9": [
    "Gulu Gulu 9",
    "구루구루 9"
  ],
  "咖啡杯犬手杖": [
    "Coffee Cup Dog Cane",
    "커피컵 강아지 지팡이"
  ],
  "咖啡杯犬气球": [
    "Coffee Cup Dog Balloon",
    "커피컵 강아지 풍선"
  ],
  "咩咩羊": [
    "Baa Baa Sheep",
    "메에 양"
  ],
  "哀悼头饰": [
    "Condolences Headband",
    "애도 머리띠"
  ],
  "哀悼手杖": [
    "Condolences Cane",
    "추모 지팡이"
  ],
  "哀悼气球": [
    "Condolences Balloon",
    "추모 풍선"
  ],
  "哀悼熊猫": [
    "Mourning the Panda",
    "판다를 애도하다"
  ],
  "哀悼纪念箱": [
    "Condolence Memorial Box",
    "조문함"
  ],
  "品克缤": [
    "Pink Bean",
    "핑크빈"
  ],
  "品克缤出租 V1": [
    "Pink Bean Rental V1",
    "핑크빈Rent V1"
  ],
  "品克缤出租 迅": [
    "Pink Bean Rental XUN",
    "핑크빈Rent XUN"
  ],
  "品克缤宝宝": [
    "Pink Bean Bazzi",
    "핑크빈배찌"
  ],
  "品克缤气球": [
    "Pink Bean Balloon",
    "핑크빈 풍선"
  ],
  "品克缤粉色喷漆": [
    "Pink Bean Pink Paint",
    "핑크빈핑크 페인트"
  ],
  "品克缤粉色染色剂": [
    "Pink Bean Pink Dye",
    "핑크빈PINK 염색약"
  ],
  "哈尔滨宝石": [
    "Harbin Gem",
    "하얼빈 보석"
  ],
  "哈迪斯": [
    "Hades",
    "하데스"
  ],
  "哈迪斯气球": [
    "Hades Balloon",
    "하데스 풍선"
  ],
  "响当当气球": [
    "Resounding Balloon",
    "우렁찬 풍선"
  ],
  "哑铃手杖": [
    "Dumbbell Cane",
    "덤벨 지팡이"
  ],
  "哪吒": [
    "Nezha",
    "나타"
  ],
  "哪吒气球": [
    "Nezha Balloon",
    "나타 풍선"
  ],
  "哭-表情气球": [
    "Cry-Emoji Balloon",
    "cry-이모티콘 풍선"
  ],
  "唇膏头饰": [
    "Lipstick Headband",
    "립스틱 머리띠"
  ],
  "唐装": [
    "Tang suit",
    "탱슈트"
  ],
  "啵啵 Z7+": [
    "BOBO Z7+",
    "보보 Z7+"
  ],
  "喜羊羊 Z7": [
    "Weslie Z7",
    "희양양 Z7"
  ],
  "喜羊羊GP赛纪念气球": [
    "Weslie GP race commemorative Balloon",
    "희양양GP 경주 기념 풍선"
  ],
  "喜羊羊宠物": [
    "Weslie Pet",
    "희양양애완동물"
  ],
  "喜羊羊手杖": [
    "Weslie Cane",
    "희양양 지팡이"
  ],
  "喜羊羊气球": [
    "Weslie Balloon",
    "희양양 풍선"
  ],
  "喜鹊": [
    "Magpie",
    "까치"
  ],
  "喜鹊 9": [
    "Magpie 9",
    "까치9"
  ],
  "喜鹊 迅": [
    "Magpie XUN",
    "까치 XUN"
  ],
  "喜鹊宝石": [
    "Magpie Gem",
    "까치 보석"
  ],
  "喜鹊手杖": [
    "Magpie Cane",
    "까치 지팡이"
  ],
  "喵咪": [
    "Meow",
    "야옹"
  ],
  "喵咪 9": [
    "Meow 9",
    "야옹 9"
  ],
  "喵咪 Z7": [
    "Meow Z7",
    "야옹 Z7"
  ],
  "喵咪SR": [
    "Meow SR",
    "야옹 SR"
  ],
  "喵咪头饰": [
    "Meow Headband",
    "야옹이 머리띠"
  ],
  "喷壶气球": [
    "Water bottle Balloon",
    "물병 풍선"
  ],
  "嘟嘟": [
    "Tutu",
    "투투"
  ],
  "嘟嘟桶头饰": [
    "Tutu Bucket Headband",
    "투투 통 머리띠"
  ],
  "嘟嘟桶气球": [
    "Tutu Bucket Balloon",
    "투투배럴 풍선"
  ],
  "嘟嘟气球": [
    "Tutu Balloon",
    "투투 풍선"
  ],
  "囍气球": [
    "Double Happiness Balloon",
    "쌍희 풍선"
  ],
  "囚车 V1": [
    "Prison Car V1",
    "감옥차 V1"
  ],
  "四不像气球": [
    "Not like Balloon",
    "시와는 달리 풍선"
  ],
  "四叶草印迹": [
    "Clover Skid Mark",
    "네잎 클로버 스키드 마크"
  ],
  "四叶草头饰": [
    "Clover Headband",
    "네잎 클로버 머리띠"
  ],
  "四叶草炫光": [
    "Clover Aura",
    "네잎 클로버 오라"
  ],
  "四号气球": [
    "Balloon No. 4",
    "4호 풍선"
  ],
  "四号老伙计气球": [
    "Old guy No. 4 Balloon",
    "4번할아버지 풍선"
  ],
  "四川888车牌": [
    "Sichuan 888 license plate",
    "쓰촨 888 번호판"
  ],
  "四方神 - 冥璃": [
    "God of the Four Directions - Ming Li",
    "사방신 - 밍리"
  ],
  "四方神 - 冥璃气球": [
    "God of the Four Directions - Mingli Balloon",
    "사방신 - 밍리 풍선"
  ],
  "四方神 - 凤炎": [
    "Four Directions God - Feng Yan",
    "사방신 - 풍연"
  ],
  "四方神 - 凤炎气球": [
    "Four Directions God - Feng Yan Balloon",
    "사방신 - 풍암 풍선"
  ],
  "四方神 - 小虎宝": [
    "God of the Four Directions - Little Tiger Baby",
    "사방신 - 작은 호랑이 아기"
  ],
  "四方神 - 朱雀儿": [
    "God of the Four Directions - Zhu Queer",
    "사방신 - Zhu Queer"
  ],
  "四方神 - 竹竹": [
    "Four Directions God - Bamboo Bamboo",
    "사방신 - 대나무 대나무"
  ],
  "四方神 - 银牙": [
    "God of the Four Directions - Silver Fang",
    "사방신 - 은니"
  ],
  "四方神 - 银牙气球": [
    "God of the Four Directions - Silver Fang Balloon",
    "사방신 - 은이빨 풍선"
  ],
  "四方神 - 青豆豆": [
    "Sifangshen-Qingdoudou",
    "스팡선-칭두도우"
  ],
  "四方神 - 龙泽": [
    "God of the Four Directions - Long Ze",
    "사방신 - 롱제"
  ],
  "四方神 - 龙泽气球": [
    "God of the Four Directions - Longze Balloon",
    "사방신 - 용제 풍선"
  ],
  "四星宝珠": [
    "Four-star orb",
    "4성 구체"
  ],
  "回忆飞宠箱": [
    "Memory Flying Pet Box",
    "메모리 플라잉 펫 상자"
  ],
  "回放摄像机": [
    "Replay Camera",
    "다시보기 카메라"
  ],
  "回放观赏券": [
    "Replay viewing ticket",
    "다시보기 관람권"
  ],
  "团队支配者箱": [
    "Team Dominator Box",
    "팀 도미네이터 상자"
  ],
  "国庆60周年纪念气球": [
    "National Day 60th Anniversary Balloon",
    "국경절 60주년 풍선"
  ],
  "国庆节一号兑换券": [
    "National Day Exchange Voucher No.1",
    "국경일 교환권 1호"
  ],
  "国庆节三号兑换券": [
    "National Day 3rd Redemption Coupon",
    "국경기념일 3차 교환권"
  ],
  "国庆节二号兑换券": [
    "National Day No. 2 Exchange Coupon",
    "국경일 2호 교환권"
  ],
  "国庆节五号兑换券": [
    "National Day Redemption Voucher on the 5th",
    "5일 국경일 교환권"
  ],
  "国庆节六号兑换券": [
    "National Day 6th Redemption Coupon",
    "국경일 6주년 교환권"
  ],
  "国庆节四号兑换券": [
    "National Day 4th Redemption Coupon",
    "국경일 4주년 교환권"
  ],
  "国庆节小屋背景": [
    "National Day Room Background",
    "국경일마이룸 배경"
  ],
  "国庆节快乐气球": [
    "Happy National Day Balloon",
    "국경일 축하 풍선"
  ],
  "国庆节手杖": [
    "National Day Cane",
    "국경일 지팡이"
  ],
  "国庆节礼盒": [
    "National Day Gift Box",
    "국경일 선물 상자"
  ],
  "国旗手杖": [
    "Flag Cane",
    "국기 지팡이"
  ],
  "国王宝宝": [
    "King Bazzi",
    "킹배찌"
  ],
  "国王的新车": [
    "The King’s New Car",
    "왕의 새 차"
  ],
  "国王的新车 HT+": [
    "The King’s New Car HT+",
    "왕의 신차 HT+"
  ],
  "国王的新车 X": [
    "The King’s New Car X",
    "왕의 새차X"
  ],
  "国际飞机 X": [
    "International Aircraft X",
    "국제항공기X"
  ],
  "图书管理员卡米拉": [
    "Camilla the Librarian",
    "사서카밀라"
  ],
  "图书管理员卡米拉气球": [
    "Librarian Camilla Balloon",
    "사서카밀라 풍선"
  ],
  "图书管理员金色眼镜": [
    "Librarian Gold Glasses",
    "사서 금안경"
  ],
  "圆月护目镜": [
    "Full Moon Goggles",
    "보름달 고글"
  ],
  "土星气球": [
    "Saturn Balloon",
    "토성 풍선"
  ],
  "土豪金头饰": [
    "Local Gold Headband",
    "럭셔리 골드 머리띠"
  ],
  "土豪金手杖": [
    "Local Gold Cane",
    "럭셔리 골드 지팡이"
  ],
  "土豪金气球": [
    "Local Gold Balloon",
    "지역 폭군 금 풍선"
  ],
  "土豪金黑杰克": [
    "Local Gold Black Jack",
    "Local gold 블랙잭"
  ],
  "圣人海盗船长": [
    "Saint Captain Lodumani",
    "성 로두마니 선장"
  ],
  "圣光天启尖锋 V1": [
    "Holy Light Apocalypse Saber V1",
    "성스러운 빛의 묵시록 세이버 V1"
  ],
  "圣光天启尖锋 V1卡片": [
    "Holy Light Apocalypse Saber V1 Card",
    "Holy Light Apocalypse 세이버 V1 카드"
  ],
  "圣光天启尖锋 迅": [
    "Holy Light Apocalypse Saber XUN",
    "성스러운 빛의 묵시록 세이버 XUN"
  ],
  "圣剑宝石": [
    "Sacred Sword Gem",
    "성검 보석"
  ],
  "圣剑手杖": [
    "Sacred Sword Cane",
    "성검 지팡이"
  ],
  "圣火头饰": [
    "Holy Fire Headband",
    "Holy Fire 머리띠"
  ],
  "圣火手杖": [
    "Holy Fire Cane",
    "Holy Fire 지팡이"
  ],
  "圣火气球": [
    "Holy Fire Balloon",
    "성불 풍선"
  ],
  "圣诞之星头饰": [
    "Christmas Star Headband",
    "크리스마스 스타 머리띠"
  ],
  "圣诞之星气球": [
    "Christmas Star Balloon",
    "크리스마스 스타 풍선"
  ],
  "圣诞仙女宠物": [
    "Christmas Fairy Pet",
    "크리스마스 요정 애완동물"
  ],
  "圣诞企鹅": [
    "Christmas Penguin",
    "크리스마스 펭귄"
  ],
  "圣诞伯伯": [
    "Uncle Christmas",
    "삼촌 크리스마스"
  ],
  "圣诞头饰": [
    "Christmas Headband",
    "크리스마스 머리띠"
  ],
  "圣诞宝宝": [
    "Christmas Bazzi",
    "크리스마스배찌"
  ],
  "圣诞宝石": [
    "Christmas Gemstone",
    "크리스마스 보석"
  ],
  "圣诞小哈士奇": [
    "Christmas Husky",
    "크리스마스 허스키"
  ],
  "圣诞小屋背景": [
    "Christmas Room Background",
    "크리스마스 마이룸 배경"
  ],
  "圣诞小麋鹿": [
    "Christmas Elk",
    "크리스마스 엘크"
  ],
  "圣诞手杖": [
    "Christmas Cane",
    "크리스마스 지팡이"
  ],
  "圣诞树头饰": [
    "Christmas Tree Headband",
    "크리스마스 트리 머리띠"
  ],
  "圣诞树宝石": [
    "Christmas Tree Gem",
    "크리스마스 트리 보석"
  ],
  "圣诞气球": [
    "Christmas Balloon",
    "크리스마스 풍선"
  ],
  "圣诞熊猫": [
    "Christmas Panda",
    "크리스마스 팬더"
  ],
  "圣诞版M4": [
    "Christmas Edition M4",
    "크리스마스 에디션 M4"
  ],
  "圣诞版猎枪": [
    "Christmas Edition Shotgun",
    "크리스마스 에디션 산탄총"
  ],
  "圣诞礼包": [
    "Christmas Gift Pack",
    "크리스마스 선물 팩"
  ],
  "圣诞礼物": [
    "Christmas gift",
    "크리스마스 선물"
  ],
  "圣诞礼盒": [
    "Christmas Gift Box",
    "크리스마스 선물 상자"
  ],
  "圣诞糖果 9": [
    "Christmas Candy 9",
    "크리스마스 캔디 9"
  ],
  "圣诞糖果 V1": [
    "Christmas Candy V1",
    "크리스마스 캔디 V1"
  ],
  "圣诞红鼻装": [
    "Christmas red nose outfit",
    "크리스마스 빨간 코 의상"
  ],
  "圣诞老人": [
    "Santa Claus",
    "산타클로스"
  ],
  "圣诞老人护目镜": [
    "Santa Goggles",
    "산타클로스 고글"
  ],
  "圣诞老人服装": [
    "Santa Claus Costume",
    "산타클로스 의상"
  ],
  "圣诞节护目镜": [
    "Christmas Goggles",
    "크리스마스 고글"
  ],
  "圣诞节气球": [
    "Christmas Balloon",
    "크리스마스 풍선"
  ],
  "圣诞节礼物手杖": [
    "Christmas Gift Cane",
    "크리스마스 선물 지팡이"
  ],
  "圣诞节礼盒": [
    "Christmas Gift Box",
    "크리스마스 선물 상자"
  ],
  "圣诞节蜡烛手杖": [
    "Christmas Candle Cane",
    "크리스마스 캔들 지팡이"
  ],
  "圣诞节车牌": [
    "Christmas License Plate",
    "크리스마스 번호판"
  ],
  "圣诞节部件箱": [
    "Christmas Parts Box",
    "크리스마스 부품 상자"
  ],
  "圣诞花环头饰": [
    "Christmas Wreath Headband",
    "크리스마스 화환 머리띠"
  ],
  "圣诞花边护目镜": [
    "Christmas Lace Goggles",
    "크리스마스 레이스 고글"
  ],
  "圣诞茜茜": [
    "Christmas Cici",
    "크리스마스시시"
  ],
  "圣诞蓝魔": [
    "Christmas Blue Devil",
    "크리스마스 블루 데빌"
  ],
  "圣诞蜡烛手杖": [
    "Christmas Candle Cane",
    "크리스마스 캔들 지팡이"
  ],
  "圣诞蜡烛气球": [
    "Christmas Candle Balloon",
    "크리스마스 캔들 풍선"
  ],
  "圣诞袜": [
    "Christmas Stocking",
    "크리스마스 스타킹"
  ],
  "圣诞袜气球": [
    "Christmas Stocking Balloon",
    "크리스마스 스타킹 풍선"
  ],
  "圣诞车": [
    "Christmas Car",
    "크리스마스 자동차"
  ],
  "圣诞金铃": [
    "Christmas Golden Bell",
    "크리스마스 골든벨"
  ],
  "圣诞铃铛气球": [
    "Christmas Bell Balloon",
    "크리스마스 벨 풍선"
  ],
  "圣诞驯鹿": [
    "Christmas Reindeer",
    "크리스마스 순록"
  ],
  "圣诞黄金齿轮": [
    "Christmas Golden Gears",
    "크리스마스 골든 기어"
  ],
  "圣诞黄金齿轮气球": [
    "Christmas Golden Gear Balloon",
    "크리스마스 골든 기어 풍선"
  ],
  "地狱犬 V1": [
    "Cerberus V1",
    "케르베로스 V1"
  ],
  "地狱犬 X": [
    "Cerberus X",
    "케르베로스 X"
  ],
  "地狱蝮蛇 HT+": [
    "Hell Viper HT+",
    "헬바이퍼 HT+"
  ],
  "地狱蝮蛇 HT+黑色版": [
    "Hell Viper HT+ Black Edition",
    "헬바이퍼 HT+ 블랙 에디션"
  ],
  "地球仪头饰": [
    "Globe Headband",
    "Globe 머리띠"
  ],
  "地球仪徽章兑换券": [
    "Globe Badge Redemption Coupon",
    "글로브 배지 교환 쿠폰"
  ],
  "地球仪气球": [
    "Globe Balloon",
    "지구본 풍선"
  ],
  "垃圾桶气球": [
    "Trash Can Balloon",
    "쓰레기통 풍선"
  ],
  "埃尼阿克": [
    "Eniak",
    "에니아크"
  ],
  "埃尼阿克头饰": [
    "Eniak Headband",
    "ENIAK 머리띠"
  ],
  "埃尼阿克护目镜": [
    "Eniak Goggles",
    "에니아크 고글"
  ],
  "埃菲尔铁塔头饰": [
    "Eiffel Tower Headband",
    "에펠탑 머리띠"
  ],
  "城堡头饰": [
    "Castle Headband",
    "성 머리띠"
  ],
  "城堡手杖": [
    "Castle Cane",
    "캐슬 지팡이"
  ],
  "城堡护目镜": [
    "Castle Goggles",
    "성 고글"
  ],
  "城堡气球": [
    "Castle Balloon",
    "성 풍선"
  ],
  "城墙头饰": [
    "City Wall Headband",
    "성벽 머리띠"
  ],
  "城镇主题气球": [
    "Town Theme Balloon",
    "마을테마 풍선"
  ],
  "城镇奖牌": [
    "Town Medal",
    "타운 메달"
  ],
  "城镇小屋背景": [
    "Town Room Background",
    "town마이룸 배경"
  ],
  "城镇赛道车牌": [
    "Town Track License Plate",
    "타운 트랙 번호판"
  ],
  "塔尔斯": [
    "Tales",
    "이야기"
  ],
  "塔尔斯 V1": [
    "Tails V1",
    "꼬리 V1"
  ],
  "塔尔斯 더미": [
    "Tails Dummy",
    "테일즈 더미"
  ],
  "塔尔斯头饰": [
    "Taers Headband",
    "테일즈 머리띠"
  ],
  "塔尔斯气球": [
    "Tails Balloon",
    "타어스 풍선"
  ],
  "塞贝克 V1": [
    "Seebeck V1",
    "제벡 V1"
  ],
  "塞贝克 V1卡片": [
    "Seebeck V1 Card",
    "Seebeck V1 카드"
  ],
  "墓地主题气球": [
    "Graveyard Themed Balloon",
    "묘지 테마 풍선"
  ],
  "墓地小屋背景": [
    "Cemetery Room Background",
    "묘지마이룸 배경"
  ],
  "墓碑头饰": [
    "Gravestone Headband",
    "묘비 머리띠"
  ],
  "墓碑气球": [
    "Gravestone Balloon",
    "묘비 풍선"
  ],
  "增益道具恢复券": [
    "Boost item recovery coupon",
    "부스트 아이템 복구 쿠폰"
  ],
  "墨线印迹": [
    "Ink Line Skid Mark",
    "먹선 스키드 마크"
  ],
  "士官气球": [
    "Sergeant Balloon",
    "풍선하사"
  ],
  "声波": [
    "Sound Wave",
    "음파"
  ],
  "声波吉米": [
    "Sonic Mobi",
    "사운드웨이브모비"
  ],
  "声波头饰": [
    "Sonic Headband",
    "Soundwave 머리띠"
  ],
  "声波气球": [
    "Sonic Balloon",
    "음파 풍선"
  ],
  "处女座气球": [
    "Virgo Balloon",
    "처녀자리 풍선"
  ],
  "处女座蓝蓝": [
    "Virgo Marid",
    "처녀자리 마리드"
  ],
  "处女座蓝蓝气球": [
    "Virgo Marid Balloon",
    "처녀자리마리드 풍선"
  ],
  "复古头饰": [
    "Vintage Headband",
    "레트로 머리띠"
  ],
  "复古小屋背景": [
    "Retro Room Background",
    "레트로마이룸 배경"
  ],
  "复古薄荷色喷漆": [
    "Retro Mint Paint",
    "레트로 민트 페인트"
  ],
  "复古薄荷色染色剂": [
    "Retro Mint Dye",
    "레트로민트 염색약"
  ],
  "复活节岛雕像头饰": [
    "Easter Island Statue Headband",
    "이스터섬 조각상 머리띠"
  ],
  "复生的金纹章": [
    "The Golden Crest of Resurrection",
    "부활의 황금 문장"
  ],
  "复生的铜纹章": [
    "The Bronze Crest of Resurrection",
    "부활의 청동 문장"
  ],
  "复生的银纹章": [
    "Silver Crest of Resurrection",
    "은빛 부활의 문장"
  ],
  "夏威夷": [
    "Hawaii",
    "하와이"
  ],
  "夏威夷太阳镜": [
    "Hawaiian Sunglasses",
    "하와이안 선글라스"
  ],
  "夏威夷游泳圈": [
    "Hawaii swimming ring",
    "하와이 수영 링"
  ],
  "夏日圣诞老人": [
    "Summer Santa Claus",
    "여름 산타클로스"
  ],
  "夏日寻宝放大镜": [
    "Summer Treasure Hunt Magnifying Glass",
    "여름 보물찾기 돋보기"
  ],
  "夏日庆典礼物盒": [
    "Summer Celebration Gift Box",
    "여름 축하 선물 상자"
  ],
  "夏日沙滩包": [
    "Summer Beach Bag",
    "여름 해변가방"
  ],
  "夏日沙滩护目镜": [
    "Summer Beach Goggles",
    "여름 해변 고글"
  ],
  "夏日特别礼盒": [
    "Summer Special Gift Box",
    "여름 특별 선물 상자"
  ],
  "夏日礼物盒": [
    "Summer Gift Box",
    "여름 선물 상자"
  ],
  "夏日飞鱼护目镜": [
    "Summer Flying Fish Goggles",
    "여름날치 고글"
  ],
  "多彩之秋": [
    "Colorful Autumn",
    "화려한 가을"
  ],
  "多彩气球炫光": [
    "Colorful Balloon Aura",
    "알록달록한 풍선 오라"
  ],
  "多彩纹样": [
    "Colorful patterns",
    "다채로운 패턴"
  ],
  "多彩风车头饰": [
    "Colorful Windmill Headband",
    "알록달록 풍차 머리띠"
  ],
  "多肉芒果 9": [
    "Succulent Mango 9",
    "즙이 풍부한 망고 9"
  ],
  "多萝西": [
    "Dorothy",
    "도로시"
  ],
  "夜明珠礼盒": [
    "Night Pearl Gift Box",
    "밤의 진주 선물 상자"
  ],
  "夜精灵 Z7": [
    "Night Elf Z7",
    "나이트 엘프 Z7"
  ],
  "夜精灵SR": [
    "Night Elf SR",
    "나이트 엘프 SR"
  ],
  "夜精灵SR魅影版": [
    "Night Elf SR Phantom Edition",
    "나이트 엘프 SR 팬텀 에디션"
  ],
  "夜鹰 9": [
    "Nighthawk 9",
    "나이트호크 9"
  ],
  "夜鹰 Z7+": [
    "Nighthawk Z7+",
    "나이트호크 Z7+"
  ],
  "夜鹰SR": [
    "Nighthawk SR",
    "나이트호크 SR"
  ],
  "夜鹰SR无限券": [
    "Nighthawk SR Unlimited Coupon",
    "나이트호크 SR 무제한 쿠폰"
  ],
  "夜鹰Z7+无限券": [
    "Nighthawk Z7+ Unlimited Coupon",
    "나이트호크 Z7+ 무제한 쿠폰"
  ],
  "大地宝石": [
    "Earth Gem",
    "지구의 보석"
  ],
  "大城堡主题气球": [
    "Big Castle Theme Balloon",
    "큰 성 테마 풍선"
  ],
  "大城堡车牌": [
    "Sabah License Plate",
    "사바주 번호판"
  ],
  "大头南瓜装": [
    "Big head pumpkin costume",
    "큰 머리 호박 의상"
  ],
  "大头狗": [
    "Big headed dog",
    "머리가 큰 개"
  ],
  "大头狗黄包车PRO": [
    "Big Dog Rickshaw PRO",
    "대형견 인력거 PRO"
  ],
  "大头狗黄包车SR": [
    "Big Dog Rickshaw SR",
    "대형개 인력거 SR"
  ],
  "大富翁金卡": [
    "Monopoly Gold Card",
    "모노폴리 골드 카드"
  ],
  "大富翁金质气球": [
    "Monopoly Gold Balloon",
    "모노폴리 골드 풍선"
  ],
  "大富翁铜卡": [
    "Monopoly Bronze Card",
    "모노폴리 브론즈 카드"
  ],
  "大富翁银卡": [
    "Monopoly Silver Card",
    "모노폴리 실버 카드"
  ],
  "大富翁银质气球": [
    "Monopoly Silver Balloon",
    "모노폴리 실버 풍선"
  ],
  "大扫除工具箱": [
    "Spring Cleaning Tool Box",
    "봄맞이 대청소 도구 상자"
  ],
  "大波斯菊": [
    "Cosmos",
    "코스모스"
  ],
  "大浇水壶": [
    "Large Watering Kettle",
    "대형 물주전자"
  ],
  "大熊猫礼盒": [
    "Gift Box for Giant Pandas",
    "자이언트 판다를 위한 선물 상자"
  ],
  "大白鲨": [
    "Jaws",
    "죠스"
  ],
  "大眼护目镜": [
    "Big Eyed Goggles",
    "큰 눈 고글"
  ],
  "大眼猫护目镜": [
    "Big-eyed cat Goggles",
    "큰눈고양이 고글"
  ],
  "大眼蛙可洛比气球": [
    "Keroppi Balloon",
    "케로케로케로피 풍선"
  ],
  "大纽扣护目镜": [
    "Big Button Goggles",
    "큰버튼 고글"
  ],
  "大耳狗气球": [
    "Cinnamoroll Balloon",
    "시나모롤 풍선"
  ],
  "大豆宝石": [
    "Soy Gemstone",
    "소이 원석"
  ],
  "大马猴战车 迅": [
    "Da Ma Monkey Chariot XUN",
    "다마 원숭이 전차 XUN"
  ],
  "大魔王天敌头饰": [
    "Headband, the natural enemy of the devil",
    "대마왕의 천적 머리띠"
  ],
  "大魔王天敌气球": [
    "Balloon, the natural enemy of the devil",
    "대마왕의 천적 풍선이 터진다"
  ],
  "大黄蜂": [
    "Bumblebee",
    "범블비"
  ],
  "大黄蜂头饰": [
    "Bumblebee Headband",
    "Bumblebee 머리띠"
  ],
  "大黄蜂宝宝": [
    "Bumblebee Bazzi",
    "범블비배찌"
  ],
  "大黄蜂气球": [
    "Bumblebee Balloon",
    "범블비 풍선"
  ],
  "大黑暗天": [
    "The Great Dark Day",
    "그레이트 다크 데이"
  ],
  "大黑暗天头饰": [
    "Big Dark Day Headband",
    "The Great Dark Day 머리띠"
  ],
  "大黑暗天手杖": [
    "Big Dark Day Cane",
    "Great Dark Day 지팡이"
  ],
  "大黑暗天气球": [
    "Great Dark Day Balloon",
    "그레이트 다크 데이 풍선"
  ],
  "大黑暗天船长": [
    "Captain of the Great Dark Sky",
    "대암흑천의 대장"
  ],
  "大鼻子梅林护目镜": [
    "Big Nose Merlin Goggles",
    "큰 코멀린 고글"
  ],
  "天下第一气球": [
    "The best Balloon in the world",
    "천하제일 풍선"
  ],
  "天使之石": [
    "Angel Stone",
    "엔젤스톤"
  ],
  "天使之翼头饰": [
    "Angel Wings Headband",
    "Angel Wings 머리띠"
  ],
  "天使之翼手杖": [
    "Angel Wings Cane",
    "Angel Wings 지팡이"
  ],
  "天使之翼气球": [
    "Angel Wings Balloon",
    "천사의 날개 풍선"
  ],
  "天使加百列": [
    "Angel Gabriel",
    "천사 가브리엘"
  ],
  "天使啵啵 HT": [
    "Angel Bobo HT",
    "엔젤 보보 HT"
  ],
  "天使宝宝": [
    "Angel Bazzi",
    "엔젤배찌"
  ],
  "天使宝宝头饰": [
    "Angel Bazzi Headband",
    "엔젤배찌 머리띠"
  ],
  "天使宝宝手杖": [
    "Angel Bazzi Cane",
    "엔젤배찌 지팡이"
  ],
  "天使宝宝护目镜": [
    "Angel Bazzi Goggles",
    "엔젤배찌 고글"
  ],
  "天使宝宝气球": [
    "Angel Bazzi Balloon",
    "엔젤배찌 풍선"
  ],
  "天使护目镜": [
    "Angel Goggles",
    "엔젤 고글"
  ],
  "天使熊猫": [
    "Angel Panda",
    "천사 팬더"
  ],
  "天使熊猫-朱雀": [
    "Angel Panda-Suzaku",
    "엔젤 판다-스자쿠"
  ],
  "天使熊猫-玄武": [
    "Angel Panda-Xuanwu",
    "천사 판다 쉬안우"
  ],
  "天使熊猫-白虎": [
    "Angel Panda-White Tiger",
    "천사판다-백호"
  ],
  "天使熊猫-青龙": [
    "Angel Panda-Qinglong",
    "천사판다-청룡"
  ],
  "天使熊猫-麒麟": [
    "Angel Panda-Qilin",
    "엔젤판다기린"
  ],
  "天使爱心": [
    "Angel Love",
    "엔젤 러브"
  ],
  "天使爱心戒指头饰": [
    "Angel Love Ring Headband",
    "Angel Love Ring 머리띠"
  ],
  "天使爱心戒指手杖": [
    "Angel Love Ring Cane",
    "Angel Love Ring 지팡이"
  ],
  "天使爱心戒指气球": [
    "Angel Love Ring Balloon",
    "Angel Love Ring 풍선"
  ],
  "天使的庇护 9": [
    "Angel’s Asylum 9",
    "천사의 정신병원 9"
  ],
  "天使翅膀": [
    "Angel Wings",
    "천사 날개"
  ],
  "天启 HT": [
    "Apocalypse HT",
    "아포칼립스 HT"
  ],
  "天启 HT 无限券": [
    "Apocalypse HT unlimited coupons",
    "Apocalypse HT 무제한 쿠폰"
  ],
  "天启 R": [
    "Apocalypse R",
    "아포칼립스 R"
  ],
  "天天向上车牌": [
    "Tiantianxiang license plate",
    "Tiantianxiang 번호판"
  ],
  "天妇罗头饰": [
    "Tempura Headband",
    "튀김 머리띠"
  ],
  "天才车手气球": [
    "Genius driver Balloon",
    "천재 드라이버 풍선"
  ],
  "天津888车牌": [
    "Tianjin 888 license plate",
    "천진 888 번호판"
  ],
  "天浪 9": [
    "Tianlang 9",
    "천랑 9"
  ],
  "天浪 HT": [
    "Tianlang HT",
    "Tianlang HT"
  ],
  "天浪 HT+": [
    "Tianlang HT+",
    "Tianlang HT+"
  ],
  "天浪 SR": [
    "Tianlang SR",
    "티안랑 SR"
  ],
  "天浪 V1": [
    "Tianlang V1",
    "Tianlang V1"
  ],
  "天浪 X": [
    "Tianlang X",
    "Tianlang X"
  ],
  "天浪 X SE": [
    "Tianlang X SE",
    "Tianlang X SE"
  ],
  "天浪 X升级宝石": [
    "Tianlang X Upgrade Gem",
    "천랑 X 업그레이드 보석"
  ],
  "天浪 Z7": [
    "Tianlang Z7",
    "Tianlang Z7"
  ],
  "天浪HT气球": [
    "Tianlang HT Balloon",
    "천랑 HT 풍선"
  ],
  "天浪SR-SE": [
    "Tianlang SR-SE",
    "Tianlang SR-SE"
  ],
  "天浪Z7气球": [
    "Tianlang Z7 Balloon",
    "Tianlang Z7 풍선"
  ],
  "天秤座气球": [
    "Libra Balloon",
    "천칭자리 풍선"
  ],
  "天秤座美美": [
    "Libra Meimei",
    "Libra메이메이"
  ],
  "天秤座美美气球": [
    "Libra Meimei Balloon",
    "천칭자리 메이메이 풍선"
  ],
  "天翊 V1": [
    "Tianyi V1",
    "Tianyi V1"
  ],
  "天蝎 9": [
    "Scorpio 9",
    "전갈자리 9"
  ],
  "天蝎 HT+": [
    "Scorpio HT+",
    "전갈자리 HT+"
  ],
  "天蝎 V1": [
    "Scorpio V1",
    "전갈자리 V1"
  ],
  "天蝎 迅": [
    "Scorpio XUN",
    "전갈자리 XUN"
  ],
  "天蝎座气球": [
    "Scorpio Balloon",
    "전갈자리 풍선"
  ],
  "天蝎座茜茜": [
    "Scorpio Cici",
    "전갈자리시시"
  ],
  "天蝎座茜茜气球": [
    "Scorpio Cici Balloon",
    "전갈자리시시 풍선"
  ],
  "天蝎气球": [
    "Scorpio Balloon",
    "전갈자리 풍선"
  ],
  "天行者 R4": [
    "Skywalker R4",
    "스카이워커 R4"
  ],
  "天行者托尼": [
    "Tony Skywalker",
    "토니 스카이워커"
  ],
  "天降财运气球": [
    "Balloon of fortune from heaven",
    "하늘에서 내려온 재물운 풍선"
  ],
  "天雷审判车手栏背景": [
    "Thunder Trial Rider Slot Background",
    "Thunder Judgment라이더 흔들리는 배경"
  ],
  "天马座小屋背景": [
    "Pegasus Room Background",
    "페가수스룸 마이 배경"
  ],
  "天马流星 HT+": [
    "Pegasus Meteor HT+",
    "페가수스 메테오 HT+"
  ],
  "天马流星 HT-R": [
    "Pegasus Meteor HT-R",
    "페가수스 메테오 HT-R"
  ],
  "太极印迹": [
    "Tai Chi Skid Mark",
    "타이치스키드 마크"
  ],
  "太极纹样": [
    "Tai Chi pattern",
    "태극권 패턴"
  ],
  "太空主题气球": [
    "Space Theme Balloon",
    "우주 테마 풍선"
  ],
  "太空护目镜": [
    "Space Goggles",
    "우주 고글"
  ],
  "太空精灵茜茜": [
    "Space Elf Cici",
    "우주요정시시"
  ],
  "太阳炫光": [
    "Sun Aura",
    "썬 오라"
  ],
  "太阳神 Z7": [
    "Helios Z7",
    "헬리오스 Z7"
  ],
  "太阳神 Z7+": [
    "Sun God Z7+",
    "태양신 Z7+"
  ],
  "太阳符文": [
    "Sun Rune",
    "썬 룬"
  ],
  "太阳花头饰": [
    "Sunflower Headband",
    "해바라기 머리띠"
  ],
  "太阳风头饰": [
    "Solar Wind Headband",
    "solarwind 머리띠"
  ],
  "失踪的葱头气球": [
    "Missing Ethen Balloon",
    "실종된 에띠 풍선"
  ],
  "头盔头饰": [
    "Helmet Headband",
    "헬멧 머리띠"
  ],
  "头饰幸运卡": [
    "Headband Lucky Card",
    "머리띠행운카드"
  ],
  "夺标护目镜": [
    "Winning Goggles",
    "낙찰 고글"
  ],
  "夺金彩蛋": [
    "Win the gold Easter egg",
    "금색 부활절 달걀을 획득하세요"
  ],
  "奇奇": [
    "Kiki",
    "키키"
  ],
  "奇奇SR": [
    "Kiki SR",
    "키키SR"
  ],
  "奇奇喷漆": [
    "Kiki Paint",
    "키키 페인트"
  ],
  "奇奇染色剂": [
    "Kiki Dye",
    "키키 염색약"
  ],
  "奇奇气球": [
    "Kiki Balloon",
    "키키 풍선"
  ],
  "奇奇的宇宙旅行气球": [
    "Kiki’s Space Travel Balloon",
    "키키의 우주여행 풍선"
  ],
  "奇幻车自选券": [
    "Fantasy Car Voucher",
    "판타지카 바우처"
  ],
  "奇迹挚爱礼盒": [
    "Miracle Love Gift Box",
    "기적의 사랑 선물 상자"
  ],
  "奈尔": [
    "Nair",
    "나이르"
  ],
  "奈尔气球": [
    "Nair Balloon",
    "나이르 풍선"
  ],
  "奈尔游泳装": [
    "Nair swimwear",
    "나이르수영복"
  ],
  "奈尔绿色喷漆": [
    "Nair Green Paint",
    "나이르그린 페인트"
  ],
  "奈尔绿色染色剂": [
    "Nair Green Dye",
    "나이르그린 염색약"
  ],
  "奈珑": [
    "Nairon",
    "나이론"
  ],
  "奈珑兔兔头饰": [
    "Nairon Bunny Headband",
    "나이롱 토끼 머리띠"
  ],
  "奈珑护目镜": [
    "Nairon Goggles",
    "나론 고글"
  ],
  "奈珑气球": [
    "Nairon Balloon",
    "나용 풍선"
  ],
  "奈琳": [
    "Narin",
    "나린"
  ],
  "奈琳气球": [
    "Narin Balloon",
    "나린 풍선"
  ],
  "奈琳游泳装": [
    "Narin swimwear",
    "나린수영복"
  ],
  "奈琳的蝴蝶结头饰": [
    "Narin’s Bow Headband",
    "나린의 리본 머리띠"
  ],
  "奔跑的月饼[中]": [
    "Running Mooncake[medium]",
    "달리는 월병[중간]"
  ],
  "奔跑的月饼[乐]": [
    "Running Mooncake [Joy]",
    "달리는 월병 [기쁨]"
  ],
  "奔跑的月饼[快]": [
    "Running Mooncake [Quick]",
    "달리는 월병 [퀵]"
  ],
  "奔跑的月饼[福]": [
    "Running Mooncake [Fortune]",
    "달리는 월병 [행운]"
  ],
  "奔跑的月饼[秋]": [
    "Running Mooncake [Autumn]",
    "런닝월병 [가을]"
  ],
  "奢华幸运水气球": [
    "Luxury Lucky Water Balloon",
    "럭셔리 럭키 워터 풍선"
  ],
  "奢华通行证": [
    "Luxury Pass",
    "럭셔리 패스"
  ],
  "奢豪 Z7": [
    "Shehao Z7",
    "셰하오 Z7"
  ],
  "奥丁": [
    "Odin",
    "오딘"
  ],
  "奥利安": [
    "Olian",
    "올리안"
  ],
  "奥尔卡": [
    "Orca",
    "오르카"
  ],
  "奥尔卡气球": [
    "Orca Balloon",
    "오르카 풍선"
  ],
  "奥林匹斯 EX": [
    "Olympus EX",
    "올림푸스 EX"
  ],
  "奥林匹斯 X": [
    "Olympus X",
    "올림푸스 X"
  ],
  "奥林匹斯冬季礼包": [
    "Olympus Winter Gift Pack",
    "올림푸스 겨울 선물 팩"
  ],
  "奥林匹斯小屋背景": [
    "Olympus Room Background",
    "올림푸스 마이룸 배경"
  ],
  "奥林匹斯气球": [
    "Olympus Balloon",
    "올림푸스 풍선"
  ],
  "女巫帽头饰": [
    "Witch Hat Headband",
    "마녀모자 머리띠"
  ],
  "女巫车牌": [
    "Witch License Plate",
    "마녀 번호판"
  ],
  "奶油手杖": [
    "Cream Cane",
    "크림 지팡이"
  ],
  "奶牛护目镜": [
    "Cow Goggles",
    "소 고글"
  ],
  "奶瓶手杖": [
    "Bottle Cane",
    "젖병 지팡이"
  ],
  "奶瓶气球": [
    "Baby Bottle Balloon",
    "아기 젖병 풍선"
  ],
  "奶酪 X": [
    "Cheese X",
    "치즈 X"
  ],
  "奶酪气球": [
    "Cheese Balloon",
    "치즈 풍선"
  ],
  "好吃的鳗鱼": [
    "Delicious eel",
    "맛있는 장어"
  ],
  "好多鱼标志气球": [
    "Many fish logo Balloon",
    "많은 물고기 로고가 풍선으로 떠오릅니다"
  ],
  "如意之珠头饰": [
    "Wishful Pearl Headband",
    "여의주 머리띠"
  ],
  "妮妮": [
    "Nini",
    "니니"
  ],
  "妮妮气球": [
    "Nini Balloon",
    "니니 풍선"
  ],
  "妲己": [
    "Daji",
    "달기"
  ],
  "妲己气球": [
    "Daji Balloon",
    "달기 풍선"
  ],
  "妲己王冠头饰": [
    "Daji Crown Headband",
    "달기크라운 머리띠"
  ],
  "妲己面具护目镜": [
    "Daji Mask Goggles",
    "달기마스크 고글"
  ],
  "姜太公": [
    "Jiang Ziya",
    "강태공"
  ],
  "姜蓝蓝": [
    "Ginger Marid",
    "진저마리드"
  ],
  "威猛 9": [
    "Wham 9",
    "왐 9"
  ],
  "威猛 9头饰": [
    "Wham 9 Headband",
    "강력한 9 머리띠"
  ],
  "威猛 9气球": [
    "Wham 9 Balloon",
    "파워풀9 풍선"
  ],
  "威猛SR": [
    "WITTMANN SR",
    "비트만 SR"
  ],
  "威豪 SR": [
    "Weihao SR",
    "웨이하오 SR"
  ],
  "威龙 9": [
    "Vyron 9",
    "바이론 9"
  ],
  "威龙 HT": [
    "Veyron HT",
    "베이론 HT"
  ],
  "威龙 HT 黄金版": [
    "Vyron HT Gold Edition",
    "바이런 HT 골드 에디션"
  ],
  "威龙 HT+": [
    "Vyron HT+",
    "바이론 HT+"
  ],
  "威龙 V1": [
    "Vyron V1",
    "바이론 V1"
  ],
  "威龙 Z7": [
    "Vyron Z7",
    "바이론 Z7"
  ],
  "威龙 Z7 GT": [
    "Vyron Z7 GT",
    "바이론 Z7 GT"
  ],
  "威龙 Z7-N": [
    "Vyron Z7-N",
    "바이론 Z7-N"
  ],
  "威龙 Z7升级部件": [
    "Vyron Z7 Upgrade Parts",
    "Vyron Z7 업그레이드 부품"
  ],
  "威龙 迅": [
    "Vyron XUN",
    "바이런 XUN"
  ],
  "威龙SR": [
    "Veyron SR",
    "베이론 SR"
  ],
  "威龙SR SE": [
    "Veyron SR SE",
    "베이론 SR SE"
  ],
  "威龙Z7无限券": [
    "Vyron Z7 Unlimited Coupon",
    "Vyron Z7 무제한 쿠폰"
  ],
  "威龙车牌": [
    "Veyron license plate",
    "베이론 번호판"
  ],
  "娃娃礼盒": [
    "Doll Gift Box",
    "인형 선물 상자"
  ],
  "娜儿": [
    "Nao",
    "나오"
  ],
  "娜儿气球": [
    "Nao Balloon",
    "나오 풍선"
  ],
  "娜儿灵魂石手杖": [
    "Nao Soul Stone Cane",
    "나오소울스톤 지팡이"
  ],
  "婚礼花束": [
    "Wedding Bouquet",
    "웨딩 부케"
  ],
  "婚纱妮妮": [
    "Wedding Dress Nini",
    "웨딩드레스니니"
  ],
  "婚纱妮妮宠物": [
    "Wedding Nini Pet",
    "웨딩드레스니니 펫"
  ],
  "婴儿凌凌": [
    "Baby Lingling",
    "베이비링링"
  ],
  "婴儿吉米": [
    "Baby Mobi",
    "베이비모비"
  ],
  "婴儿吉米气球": [
    "Baby Mobi Balloon",
    "베이비모비 풍선"
  ],
  "婴儿嘟嘟": [
    "Baby Tutu",
    "베이비 투투"
  ],
  "婴儿嘟嘟气球": [
    "Baby Tutu Balloon",
    "아기 투투 풍선"
  ],
  "婴儿嘟嘟炫光": [
    "Baby Tutu Aura",
    "베이비 투투 오라"
  ],
  "婴儿奶瓶手杖": [
    "Baby Bottle Cane",
    "젖병 지팡이"
  ],
  "婴儿宝宝": [
    "Baby Bazzi",
    "베이비배찌"
  ],
  "婴儿宝宝喷漆": [
    "Baby Bazzi Paint",
    "베이비 배찌 페인트"
  ],
  "婴儿宝宝染色剂": [
    "Baby Bazzi Dye",
    "Baby배찌 염색약"
  ],
  "婴儿宝宝气球": [
    "Baby Bazzi Balloon",
    "Baby배찌 풍선"
  ],
  "婴儿宝宝熊猫装": [
    "Baby Bazzi Panda Outfit",
    "아기 배찌 팬더 의상"
  ],
  "婴儿床铃头饰": [
    "Crib Bell Headband",
    "Crib Bell 머리띠"
  ],
  "婴儿海盗团眼罩": [
    "Baby Pirate Crew Eye Mask",
    "아기해적단 아이마스크"
  ],
  "婴儿海盗船长": [
    "Baby Captain Lodumani",
    "베이비 로두마니 선장"
  ],
  "婴儿用红色护目镜": [
    "Red Goggles for Baby",
    "아기용 레드 고글"
  ],
  "婴儿用黄色护目镜": [
    "Yellow Goggles for Baby",
    "아기용 노란색 고글"
  ],
  "婴儿皮蛋": [
    "Baby Dao",
    "베이비다오"
  ],
  "婴儿皮蛋喷漆": [
    "Baby Dao Paint",
    "베이비 다오 페인트"
  ],
  "婴儿皮蛋奶嘴": [
    "Baby Dao Pacifier",
    "베이비 다오 젖꼭지"
  ],
  "婴儿皮蛋染色剂": [
    "Baby Dao Dye",
    "아기 다오 염색약"
  ],
  "婴儿皮蛋气球": [
    "Baby Dao Balloon",
    "베이비다오 풍선"
  ],
  "婴儿皮蛋熊猫装": [
    "Baby Dao Panda Outfit",
    "베이비 다오판다 의상"
  ],
  "婴儿胖墩": [
    "Baby Kephi",
    "베이비케피"
  ],
  "婴儿胖墩喷漆": [
    "Baby Kephi Paint",
    "Baby케피 페인트"
  ],
  "婴儿胖墩奶嘴": [
    "Baby Kephi Pacifier",
    "베이비 케피 젖꼭지"
  ],
  "婴儿胖墩染色剂": [
    "Baby Kephi Dye",
    "Baby케피 염색약"
  ],
  "婴儿角色兑换券": [
    "Baby Character Voucher",
    "아기 캐릭터 이용권"
  ],
  "婴儿车 迅": [
    "Stroller XUN",
    "유모차 XUN"
  ],
  "婴儿鑫鑫": [
    "Baby Xinxin",
    "베이비신신"
  ],
  "婴儿雯雯": [
    "Baby Wenwen",
    "베이비원원"
  ],
  "婴儿雯雯奶嘴": [
    "Baby Wenwen Pacifier",
    "아기 원원 젖꼭지"
  ],
  "婴儿雯雯气球": [
    "Baby Wenwen Balloon",
    "Baby원원 풍선"
  ],
  "婴儿雯雯熊猫装": [
    "Baby Wenwen Panda Outfit",
    "베이비 원원팬더 의상"
  ],
  "婴儿黑妞": [
    "Baby Dizni",
    "베이비디지니"
  ],
  "婴儿黑妞喷漆": [
    "Baby Dizni Paint",
    "Baby디지니 페인트"
  ],
  "婴儿黑妞奶嘴": [
    "Baby Dizni Pacifier",
    "베이비 디지니 젖꼭지"
  ],
  "婴儿黑妞染色剂": [
    "Baby Dizni Dye",
    "베이비 디지니 염색약"
  ],
  "婴儿黑妞气球": [
    "Baby Dizni Balloon",
    "베이비디지니 풍선"
  ],
  "婴儿黑妞熊猫装": [
    "Baby Dizni Panda Outfit",
    "베이비 디지니팬더 의상"
  ],
  "嫉妒气球": [
    "Jealous Balloon",
    "질투 풍선"
  ],
  "嫦娥": [
    "Chang'e",
    "창어"
  ],
  "嫦娥月光气球": [
    "Chang'e Moonlight Balloon",
    "창어달빛 풍선"
  ],
  "嫦娥月光装": [
    "Chang'e Moonlight Outfit",
    "창어 달빛 의상"
  ],
  "嫦娥的幸运宝石": [
    "Chang’e’s Lucky Gem",
    "창어의 행운의 보석"
  ],
  "嫦娥的幸运宝石气球": [
    "Chang’e’s Lucky Gem Balloon",
    "항아의 행운 보석 풍선"
  ],
  "嫩豆腐头饰": [
    "Soft Tofu Headband",
    "연두부 머리띠"
  ],
  "嫩豆腐手杖": [
    "Silver Tofu Cane",
    "은두부 지팡이"
  ],
  "嫩豆腐气球": [
    "Silver Tofu Balloon",
    "은두부 풍선"
  ],
  "孔明灯": [
    "Kongming Lantern",
    "콩밍 랜턴"
  ],
  "孔明灯头饰": [
    "Kongming Lantern Headband",
    "Kongming Lantern 머리띠"
  ],
  "孔明灯炫光": [
    "Kongming Lantern Aura",
    "콩밍 랜턴 오라"
  ],
  "孔明灯车手栏背景": [
    "Kongming Lantern Rider Slot Background",
    "Kongming Lantern 엄청나게 많은 배경"
  ],
  "孙大英": [
    "Sun Daying",
    "일데이잉"
  ],
  "孙权": [
    "Sun Quan",
    "손권"
  ],
  "孙权 迅": [
    "Sun Quan XUN",
    "손권순 XUN"
  ],
  "孙权气球": [
    "Sun Quan Balloon",
    "손권 풍선"
  ],
  "孝之卡片": [
    "Card of Filial Piety",
    "효도 카드"
  ],
  "孤独灵魂石": [
    "Lonely Soul Stone",
    "외로운 영혼석"
  ],
  "孤独灵魂石手杖": [
    "Lonely Soul Stone Cane",
    "Lonely Soul Stone 지팡이"
  ],
  "学生会长凯罗": [
    "Student Council President Kairo",
    "학생회장카이로"
  ],
  "学生会长贝洛": [
    "Student Council President Bello",
    "학생회장벨로"
  ],
  "学生夏日圣诞老人": [
    "Student Summer Santa Claus",
    "학생 여름 산타클로스"
  ],
  "学生皮蛋": [
    "Student Dao",
    "학생다오"
  ],
  "学生葱头": [
    "Student Ethen",
    "학생에띠"
  ],
  "学生雯雯": [
    "Student Wenwen",
    "학생원원"
  ],
  "学生黑杰克": [
    "Student Black Jack",
    "학생블랙잭"
  ],
  "学霸茜茜": [
    "Xueba Cici",
    "쉬에바시시"
  ],
  "宁夏888车牌": [
    "Ningxia 888 license plate",
    "닝샤 888 번호판"
  ],
  "宇航员皮蛋": [
    "Astronaut Dao",
    "우주비행사다오"
  ],
  "宇航员皮蛋头饰": [
    "Astronaut Dao Headband",
    "우주비행사다오 머리띠"
  ],
  "宇航员皮蛋工具箱": [
    "Astronaut Dao Toolbox",
    "우주비행사 다오툴박스"
  ],
  "宇航员皮蛋手杖": [
    "Astronaut Dao Cane",
    "우주비행사다오 지팡이"
  ],
  "宇航员皮蛋护目镜": [
    "Astronaut Dao Goggles",
    "우주비행사다오 고글"
  ],
  "宇航员皮蛋炫光": [
    "Astronaut Dao Aura",
    "우주비행사 다오 오라"
  ],
  "守门员手套气球": [
    "Goalkeeper Gloves Balloon",
    "골키퍼 장갑 풍선"
  ],
  "安全帽头饰": [
    "Hard hat Headband",
    "안전모 머리띠"
  ],
  "安可手杖": [
    "Encore Cane",
    "앙코르 지팡이"
  ],
  "安安鸟气球": [
    "Anan Bird Balloon",
    "안안 새 풍선"
  ],
  "安徽888车牌": [
    "Anhui 888 license plate",
    "안후이 888 번호판"
  ],
  "安心熊猫": [
    "Anxin Panda",
    "안신 팬더"
  ],
  "安慰礼盒": [
    "Comfort Gift Box",
    "위로 선물 상자"
  ],
  "完美任务宝石": [
    "Perfect Mission Gem",
    "완벽한 미션 젬"
  ],
  "完美型白色方向盘": [
    "Perfect white steering wheel",
    "완벽한 흰색 핸들"
  ],
  "完美型黑色方向盘": [
    "Perfect black steering wheel",
    "완벽한 검정색 스티어링 휠"
  ],
  "宙斯": [
    "Zeus",
    "제우스"
  ],
  "宙斯手杖": [
    "Zeus Cane",
    "제우스 지팡이"
  ],
  "宙斯气球": [
    "Zeus Balloon",
    "제우스 풍선"
  ],
  "宝宝": [
    "Bazzi",
    "배찌"
  ],
  "宝宝SR": [
    "Bazzi SR",
    "배찌SR"
  ],
  "宝宝三文鱼寿司气球": [
    "Bazzi Salmon Sushi Balloon",
    "배찌연어초밥 풍선"
  ],
  "宝宝三文鱼寿司装": [
    "Bazzi Salmon Sushi Pack",
    "배찌연어 스시 팩"
  ],
  "宝宝专用车PRO": [
    "Bazzi Special Car PRO",
    "배찌특수목적차량 PRO"
  ],
  "宝宝企鹅装": [
    "Bazzi Penguin Outfit",
    "배찌펭귄 의상"
  ],
  "宝宝千斤坠必杀技": [
    "Bazzi's special move",
    "배찌천금낙하의 필살기"
  ],
  "宝宝夏威夷装": [
    "Bazzi Hawaiian Outfit",
    "배찌하와이안 의상"
  ],
  "宝宝宠物": [
    "Bazzi Pet",
    "배찌 펫"
  ],
  "宝宝必杀技头饰": [
    "Bazzi’s special move Headband",
    "배찌 머리띠"
  ],
  "宝宝快递员气球": [
    "Bazzi Courier Balloon",
    "배찌 택배 풍선"
  ],
  "宝宝快递员装": [
    "Bazzi courier outfit",
    "배찌 택배복"
  ],
  "宝宝战斗气球": [
    "Bazzi Battle Balloon",
    "배치배틀 풍선"
  ],
  "宝宝战斗车 迅": [
    "Bazzi Combat Vehicle XUN",
    "배찌 전투차량 XUN"
  ],
  "宝宝新年装": [
    "Bazzi New Year Outfit",
    "배찌새해 의상"
  ],
  "宝宝桃子装": [
    "Bazzi peach outfit",
    "배찌복숭아옷"
  ],
  "宝宝武术熊猫装": [
    "Bazzi Martial Arts Panda Outfit",
    "배찌무술 팬더 의상"
  ],
  "宝宝毁灭者SR": [
    "Bazzi Destroyer SR",
    "배찌Destroyer SR"
  ],
  "宝宝毁灭者SR升级包": [
    "Bazzi Destroyer SR Upgrade Pack",
    "배찌Destroyer SR 업그레이드 팩"
  ],
  "宝宝毁灭者SR无限券": [
    "Bazzi Destroyer SR Unlimited Coupon",
    "배찌Destroyer SR 무제한 쿠폰"
  ],
  "宝宝气球": [
    "Bazzi Balloon",
    "배찌 풍선"
  ],
  "宝宝消防员气球": [
    "Bazzi Firefighter Balloon",
    "배찌소방관 풍선"
  ],
  "宝宝熊猫装": [
    "Bazzi Panda Outfit",
    "배찌팬더 의상"
  ],
  "宝宝爱心气球": [
    "Bazzi Heart Balloon",
    "배찌 하트 풍선"
  ],
  "宝宝的1号宝石": [
    "Bazzi’s No. 1 Jewel",
    "배찌의 1위 보석"
  ],
  "宝宝的2号宝石": [
    "Bazzi’s Gem No. 2",
    "배찌의 2위 보석"
  ],
  "宝宝的3号宝石": [
    "Bazzi’s Gem No. 3",
    "배찌의 3위 보석"
  ],
  "宝宝的4号宝石": [
    "Bazzi’s Gem No. 4",
    "배찌의 4번 보석"
  ],
  "宝宝的5号宝石": [
    "Bazzi’s Gem No. 5",
    "배찌의 5위 보석"
  ],
  "宝宝的6号宝石": [
    "Bazzi’s Gem No. 6",
    "배찌의 6번 보석"
  ],
  "宝宝的幸运宝石": [
    "Bazzi’s Lucky Gem",
    "배찌의 행운의 보석"
  ],
  "宝宝的幸运宝石气球": [
    "Bazzi’s Lucky Gem Balloon",
    "배찌의 행운의 보석 풍선"
  ],
  "宝宝的幸运红包": [
    "Bazzi’s lucky red envelope",
    "배찌의 행운의 빨간 봉투"
  ],
  "宝宝的幸运金币": [
    "Lucky Lucci by Bazzi",
    "배찌의 행운의 루찌"
  ],
  "宝宝的手杖": [
    "Bazzi’s Cane",
    "배찌의 지팡이"
  ],
  "宝宝的手杖气球": [
    "Bazzi’s Cane Balloon",
    "배찌의 포인터 풍선"
  ],
  "宝宝的数字箱": [
    "Bazzi’s Digital Box",
    "배찌의 디지털박스"
  ],
  "宝宝的特制宝石": [
    "Bazzi’s special gem",
    "배찌의 특별한 보석"
  ],
  "宝宝的追忆怀旧魔盒": [
    "Bazzi’s Nostalgic Box of Memories",
    "배찌의 그리운 추억의 상자"
  ],
  "宝宝的金币宝石": [
    "Lucci Gem by Bazzi",
    "배찌의 루찌 보석"
  ],
  "宝宝的雪花宝石": [
    "Bazzi’s Snowflake Gem",
    "배찌의 눈꽃 보석"
  ],
  "宝宝的雪花气球": [
    "Bazzi’s Snowflake Balloon",
    "배찌의 눈송이 풍선"
  ],
  "宝宝秃鹰装": [
    "Bazzi Vulture Outfit",
    "배찌Vulture Outfit"
  ],
  "宝宝罐头气球": [
    "Bazzi Canned Balloon",
    "배찌통조림 풍선"
  ],
  "宝宝色拉酱气球": [
    "Bazzi Salad Dressing Balloon",
    "배찌샐러드드레싱 풍선"
  ],
  "宝宝角色自选券": [
    "Bazzi Character Voucher",
    "배찌캐릭터 이용권"
  ],
  "宝宝计划 迅": [
    "Bazzi Project XUN",
    "배찌Plan XUN"
  ],
  "宝宝追击者": [
    "Bazzi Chaser",
    "배찌Chaser"
  ],
  "宝宝金牌头饰": [
    "Bazzi Gold Headband",
    "배찌 금메달 머리띠"
  ],
  "宝宝金牌气球": [
    "Bazzi Gold Balloon",
    "배찌금메달 풍선"
  ],
  "宝宝闰月箱": [
    "Bazzi leap month box",
    "배찌 윤달상자"
  ],
  "宝宝雨衣服饰": [
    "Bazzi Raincoat Accessories",
    "배찌비옷 액세서리"
  ],
  "宝宝雪人 迅": [
    "Bazzi Snowman XUN",
    "배찌눈사람 XUN"
  ],
  "宝宝驯鹿装": [
    "Bazzi Reindeer Outfit",
    "배찌순록 의상"
  ],
  "宝宝魔法棒": [
    "Bazzi Magic Wand",
    "배찌Magic Wand"
  ],
  "宝宝黑杰克假发": [
    "Bazzi Black Jack Wig",
    "배찌블랙잭 가발"
  ],
  "宝石开采场小屋背景": [
    "Gem mining site Room Background",
    "보석 채굴 현장 마이룸 배경"
  ],
  "宝石彩蛋": [
    "Gem Easter Egg",
    "보석 부활절 달걀"
  ],
  "宝蓝棒棒糖 HT+": [
    "Sapphire Blue Lollipop HT+",
    "사파이어 블루 롤리팝 HT+"
  ],
  "宝蓝棒棒糖 HT-R": [
    "Sapphire Blue Lollipop HT-R",
    "사파이어 블루 롤리팝 HT-R"
  ],
  "宝贝玩具箱": [
    "Baby Toy Box",
    "아기 장난감 상자"
  ],
  "实习生海盗船长": [
    "Intern Captain Lodumani",
    "인턴 로두마니 선장"
  ],
  "实物抽奖券": [
    "Physical raffle ticket",
    "실물 추첨권"
  ],
  "宠物兑换券": [
    "Pet Exchange Voucher",
    "애완동물 교환권"
  ],
  "宠物升级配件": [
    "Pet Upgrade Accessories",
    "애완동물 업그레이드 액세서리"
  ],
  "宠物幸运卡": [
    "Pet Lucky Card",
    "애완동물 행운카드"
  ],
  "宠物无限券": [
    "Unlimited pet coupons",
    "애완동물 무제한 쿠폰"
  ],
  "宠物纸": [
    "Pet paper",
    "페트 종이"
  ],
  "宠物齿轮": [
    "Pet Gear",
    "애완동물 기어"
  ],
  "宠物齿轮气球": [
    "Pet Gear Balloon",
    "펫 기어 풍선"
  ],
  "富豪迪凯龙 9": [
    "Regal Di Kailong 9",
    "리갈 디 카일롱 9"
  ],
  "富豪迪凯龙 9 XE": [
    "VALUE DICAIRON 9 XE",
    "가치 DICAIRON 9 XE"
  ],
  "对讲机手杖": [
    "Intercom Cane",
    "무전기 지팡이"
  ],
  "寻宝角色齿轮": [
    "Treasure Hunt Character Gear",
    "보물찾기 캐릭터 기어"
  ],
  "导弹头饰": [
    "Missile Headband",
    "미사일 머리띠"
  ],
  "导弹数量+1卡片": [
    "Missile quantity +1 card",
    "미사일 수량 +1 카드"
  ],
  "导弹数量+2卡片": [
    "Missile quantity +2 card",
    "미사일 수량 +2 카드"
  ],
  "导弹数量+3卡片": [
    "Missile quantity +3 card",
    "미사일 수량 +3 카드"
  ],
  "导弹气球": [
    "Missile Balloon",
    "미사일 풍선"
  ],
  "寿司气球": [
    "Sushi Balloon",
    "스시 풍선"
  ],
  "封印的魔法书气球": [
    "Sealed Magic Book Balloon",
    "봉인된 마법의 책 풍선"
  ],
  "封神传说 - 光的引导小屋背景": [
    "Legend of the Gods - Guidance of Light Room Background",
    "Legend of the Gods - Guidance of Light마이룸 배경"
  ],
  "封神传说-笼罩的阴影小屋背景": [
    "Legend of the Gods-Shrouded Shadow Room Background",
    "신들의 전설 - 가려진 그림자 마이룸 배경"
  ],
  "封神传说主题气球": [
    "Fengshen Legend Theme Balloon",
    "신들의 전설 테마 풍선"
  ],
  "射手座气球": [
    "Sagittarius Balloon",
    "궁수자리 풍선"
  ],
  "射手座神秘工头": [
    "Sagittarius Mysterious Foreman",
    "궁수자리수께끼의 반장"
  ],
  "射手座神秘工头气球": [
    "Sagittarius Mysterious Foreman Balloon",
    "궁수자리수수께끼의 반장 풍선"
  ],
  "射手村小屋背景": [
    "Shooter Village Room Background",
    "Shooter Village마이룸 배경"
  ],
  "小乖": [
    "Uni",
    "우니"
  ],
  "小乖SR": [
    "Uni SR",
    "우니SR"
  ],
  "小乖专用车PRO": [
    "Uni Special Car PRO",
    "우니특수목적차량PRO"
  ],
  "小乖咕咕鸡装": [
    "Uni Gugu Chicken Costume",
    "우니구구치킨 의상"
  ],
  "小乖射线必杀技": [
    "Uni Ray Special Move",
    "우니레이의 특별한 움직임"
  ],
  "小乖幽灵装": [
    "Uni Ghost Outfit",
    "우니유령 의상"
  ],
  "小乖护齿套装": [
    "Uni Mouthguard Set",
    "우니마우스가드 세트"
  ],
  "小乖月兔装": [
    "Uni Moon Rabbit Outfit",
    "우니달토끼 의상"
  ],
  "小乖气球": [
    "Uni Balloon",
    "우니 풍선"
  ],
  "小乖的幸运宝石": [
    "Uni’s Lucky Gem",
    "우니의 행운의 보석"
  ],
  "小乖的幸运宝石气球": [
    "Uni’s Lucky Gem Balloon",
    "우니의 행운의 보석 풍선"
  ],
  "小乖计划 迅": [
    "Uni Plan XUN",
    "우니플랜 XUN"
  ],
  "小乖飞燕装": [
    "Uni Feiyan outfit",
    "우니페이얀 의상"
  ],
  "小品克缤": [
    "Little Pink Bean",
    "작은핑크빈"
  ],
  "小哈士奇": [
    "Little Husky",
    "리틀 허스키"
  ],
  "小哈士奇气球": [
    "Little Husky Balloon",
    "작은 허스키 풍선"
  ],
  "小天使宠物": [
    "Little Angel Pet",
    "꼬마 천사 애완동물"
  ],
  "小小信任凭证": [
    "Little Certificate of Trust",
    "작은 신뢰 증명서"
  ],
  "小小铃铛棒": [
    "Little Bell Stick",
    "꼬마벨스틱"
  ],
  "小强": [
    "Mos",
    "모스"
  ],
  "小强SR": [
    "Mos SR",
    "모스SR"
  ],
  "小强卡丁车": [
    "Mos Kart",
    "모스카트"
  ],
  "小强咕咕鸡装": [
    "Mos Gugu Chicken Costume",
    "모스구구치킨 의상"
  ],
  "小强晕晕锤必杀技": [
    "Mos’s stun hammer special move",
    "모스스턴 해머 필살기"
  ],
  "小强松鼠装": [
    "Mos Squirrel Outfit",
    "모스다람쥐 의상"
  ],
  "小强气球": [
    "Mos Balloon",
    "모스 풍선"
  ],
  "小强的幸运宝石": [
    "Mos’ Lucky Gem",
    "모스의 행운의 보석"
  ],
  "小强的幸运宝石气球": [
    "Mos’ Lucky Gem Balloon",
    "모스의 행운의 보석 풍선"
  ],
  "小强计划 迅": [
    "Mos Plan XUN",
    "모스 프로젝트 XUN"
  ],
  "小悟空": [
    "Little Wukong",
    "꼬마 오공"
  ],
  "小悟空气球": [
    "Little Goku Balloon",
    "꼬마 손오공 풍선"
  ],
  "小提琴 V1": [
    "Violin V1",
    "바이올린 V1"
  ],
  "小斑点狗": [
    "Little Dalmatian",
    "꼬마 달마시안"
  ],
  "小柴犬": [
    "Little Shiba Inu",
    "꼬마 시바견"
  ],
  "小柴犬头饰": [
    "Little Shiba Inu Headband",
    "꼬마 시바견 머리띠"
  ],
  "小柴犬手杖": [
    "Little Shiba Inu Cane",
    "꼬마 시바견 지팡이"
  ],
  "小树苗": [
    "Small sapling",
    "작은 묘목"
  ],
  "小浣熊 HT": [
    "Little Raccoon HT",
    "꼬마 너구리 HT"
  ],
  "小浣熊宠物": [
    "Little raccoon pet",
    "작은 너구리 애완동물"
  ],
  "小浣熊气球": [
    "Little Raccoon Balloon",
    "꼬마 너구리가 풍선을 터뜨립니다"
  ],
  "小海鸥": [
    "Little seagull",
    "꼬마갈매기"
  ],
  "小火猴": [
    "Little Fire Monkey",
    "꼬마불원숭이"
  ],
  "小火猴升级箱": [
    "Little Fire Monkey Upgrade Box",
    "리틀 파이어 몽키 업그레이드 상자"
  ],
  "小熊蜂蜜罐气球": [
    "Balloon Honey Jar",
    "꼬마곰 꿀단지 풍선"
  ],
  "小狮王": [
    "Little Lion King",
    "꼬마 사자왕"
  ],
  "小猫头饰": [
    "Kitten Headband",
    "아기 고양이 머리띠"
  ],
  "小猫铃铛气球": [
    "Kitten Bell Balloon",
    "고양이 벨 풍선"
  ],
  "小白熊": [
    "Little White Bear",
    "작은 백곰"
  ],
  "小绵羊PRO": [
    "Little Sheep PRO",
    "작은 양 PRO"
  ],
  "小绵羊SR": [
    "Little Sheep SR",
    "꼬마양 SR"
  ],
  "小绵羊SR-R": [
    "Little Sheep SR-R",
    "꼬마양 SR-R"
  ],
  "小绵羊气球": [
    "Little Sheep Balloon",
    "꼬마양 풍선"
  ],
  "小绵羊车牌": [
    "Little Sheep License Plate",
    "꼬마양 번호판"
  ],
  "小绿水灵": [
    "Little Green Water Spirit",
    "작은 녹색 물의 정령"
  ],
  "小芒果叉手杖": [
    "Small Mango Fork Cane",
    "소형 망고포크 지팡이"
  ],
  "小芙洛拉": [
    "Little Flora",
    "리틀 플로라"
  ],
  "小苹果 9": [
    "Little Apple 9",
    "리틀애플 9"
  ],
  "小苹果头饰": [
    "Little Apple Headband",
    "작은사과 머리띠"
  ],
  "小苹果气球": [
    "Little Apple Balloon",
    "리틀사과 풍선"
  ],
  "小莫曼": [
    "Little Moman",
    "소모만"
  ],
  "小蓝龙盒": [
    "Little Blue Dragon Box",
    "작은 청룡 상자"
  ],
  "小象公主": [
    "Little Elephant Princess",
    "꼬마 코끼리 공주"
  ],
  "小象王子": [
    "Little Elephant Prince",
    "꼬마 코끼리 왕자"
  ],
  "小青": [
    "Xiaoqing",
    "샤오칭"
  ],
  "小青气球": [
    "Xiaoqing Balloon",
    "샤오칭 풍선"
  ],
  "小飞侠PRO": [
    "Peter Pan PRO",
    "피터팬 PRO"
  ],
  "小骷髅": [
    "Little Skeleton",
    "작은 해골"
  ],
  "小骷髅手杖": [
    "Little Skeleton Cane",
    "꼬마해골 지팡이"
  ],
  "小骷髅气球": [
    "Little Skeleton Balloon",
    "꼬마 해골 풍선"
  ],
  "小骷髅阵营宝石": [
    "Little Skeleton Camp Gem",
    "리틀 스켈레톤 캠프 보석"
  ],
  "小魔女黑妞": [
    "Little Witch Dizni",
    "꼬마마녀디지니"
  ],
  "小鲨鱼": [
    "Baby Shark",
    "아기상어"
  ],
  "小鲫鱼": [
    "Little crucian carp",
    "작은 붕어"
  ],
  "小鸡 Z7": [
    "Chick Z7",
    "병아리 Z7"
  ],
  "小鸡宝石": [
    "Chick Gem",
    "병아리 보석"
  ],
  "小鸡气球": [
    "Chick Balloon",
    "병아리 풍선"
  ],
  "小黄手杖": [
    "Little Yellow Cane",
    "꼬마 노랑 지팡이"
  ],
  "小黑虎": [
    "Little Black Tiger",
    "꼬마 흑호랑이"
  ],
  "小鼓气球": [
    "Snare Drum Balloon",
    "작은 북 풍선"
  ],
  "少女托尔": [
    "Girl Thor",
    "소녀토르"
  ],
  "少女托尔气球": [
    "Girl Thor Balloon",
    "소녀 토르 풍선"
  ],
  "少女洛基": [
    "Girl Loki",
    "소녀로키"
  ],
  "少女洛基气球": [
    "Girl Loki Balloon",
    "소녀 로키 풍선"
  ],
  "少尉": [
    "Lieutenant",
    "소위"
  ],
  "少尉气球": [
    "Lieutenant Balloon",
    "소위 풍선"
  ],
  "少年赫拉克勒斯": [
    "Young Heracles",
    "어린 헤라클레스"
  ],
  "少年赫拉克勒斯气球": [
    "Young Heracles Balloon",
    "어린 헤라클레스 풍선"
  ],
  "尖锋 9": [
    "Saber 9",
    "세이버 9"
  ],
  "尖锋 9 LE": [
    "Saber 9 LE",
    "세이버 9 LE"
  ],
  "尖锋 9气球": [
    "Saber 9 Balloon",
    "세이버 9 풍선"
  ],
  "尖锋 C1": [
    "Saber C1",
    "세이버 C1"
  ],
  "尖锋 E2": [
    "Saber E2",
    "세이버 E2"
  ],
  "尖锋 G3": [
    "Saber G3",
    "세이버 G3"
  ],
  "尖锋 HT": [
    "Saber HT",
    "세이버 HT"
  ],
  "尖锋 HT LE": [
    "Saber HT LE",
    "세이버 HT LE"
  ],
  "尖锋 HT+": [
    "Saber HT+",
    "세이버 HT+"
  ],
  "尖锋 HT+ LE": [
    "Saber HT+ LE",
    "세이버 HT+ LE"
  ],
  "尖锋 HT+ W": [
    "Saber HT+ W",
    "세이버 HT+ W"
  ],
  "尖锋 HT+ 红色版": [
    "Saber HT+ Red Edition",
    "세이버 HT+ 레드 버전"
  ],
  "尖锋 HTXE": [
    "Saber HTXE",
    "세이버 HTXE"
  ],
  "尖锋 PRO": [
    "Saber PRO",
    "세이버 PRO"
  ],
  "尖锋 PRO-R": [
    "Saber PRO-R",
    "세이버 PRO-R"
  ],
  "尖锋 PRO-R箱": [
    "Saber PRO-R Box",
    "세이버 PRO-R 박스"
  ],
  "尖锋 R4": [
    "Saber R4",
    "세이버 R4"
  ],
  "尖锋 SR-R": [
    "Saber SR-R",
    "세이버 SR-R"
  ],
  "尖锋 SR-R箱": [
    "Saber SR-R Case",
    "세이버 SR-R 박스"
  ],
  "尖锋 SRX V1": [
    "Saber SRX V1",
    "세이버 SRX V1"
  ],
  "尖锋 SRX V1卡片": [
    "Saber SRX V1 Card",
    "세이버 SRX V1 카드"
  ],
  "尖锋 V1": [
    "Saber V1",
    "세이버 V1"
  ],
  "尖锋 V1卡片": [
    "Saber V1 Card",
    "세이버 V1 카드"
  ],
  "尖锋 X": [
    "Saber X",
    "세이버 X"
  ],
  "尖锋 X头饰": [
    "Saber X Headband",
    "세이버 X 머리띠"
  ],
  "尖锋 X手杖": [
    "Saber X Cane",
    "세이버 X 지팡이"
  ],
  "尖锋 X气球": [
    "Saber X Balloon",
    "세이버 X 풍선"
  ],
  "尖锋 X烈焰祥龙": [
    "Saber X Blazing Auspicious Dragon",
    "세이버 X 화염 서룡"
  ],
  "尖锋 X烈焰祥龙卡片": [
    "Saber X Blazing Auspicious Dragon Card",
    "세이버 X 화염 서룡 카드"
  ],
  "尖锋 X箱": [
    "Saber X Box",
    "세이버 X 박스"
  ],
  "尖锋 Z7": [
    "Saber Z7",
    "세이버 Z7"
  ],
  "尖锋 Z7+": [
    "Saber Z7+",
    "세이버 Z7+"
  ],
  "尖锋 Z7+圣诞版": [
    "Saber Z7+ Christmas Edition",
    "세이버 Z7+ 크리스마스 에디션"
  ],
  "尖锋 Z7+徽章气球": [
    "Saber Z7+ Badge Balloon",
    "세이버 Z7+배지 풍선"
  ],
  "尖锋 Z7-R": [
    "Saber Z7-R",
    "세이버 Z7-R"
  ],
  "尖锋 Z7折扣券": [
    "Saber Z7 discount coupon",
    "세이버 Z7 할인 쿠폰"
  ],
  "尖锋 Z7气球": [
    "Saber Z7 Balloon",
    "세이버 Z7 풍선"
  ],
  "尖锋 烈焰祥龙 V1": [
    "Saber Flame Xianglong V1",
    "세이버 Flame Xianglong V1"
  ],
  "尖锋 迅": [
    "Saber XUN",
    "세이버 XUN"
  ],
  "尖锋 迅箱": [
    "Saber XUN Box",
    "세이버 XUN 박스"
  ],
  "尖锋6.5": [
    "Saber 6.5",
    "세이버6.5"
  ],
  "尖锋PRO-G型": [
    "Saber PRO-G type",
    "세이버PRO-G형"
  ],
  "尖锋SR": [
    "Saber SR",
    "세이버SR"
  ],
  "尖锋SR地狱火": [
    "Saber SR Hellfire",
    "세이버SR 헬파이어"
  ],
  "尖锋SR地狱火套件": [
    "Saber SR Hellfire Kit",
    "세이버SR 헬파이어 키트"
  ],
  "尖锋SR无限券": [
    "Saber SR unlimited coupons",
    "세이버SR 무제한 쿠폰"
  ],
  "尖锋Z7+无限券": [
    "Saber Z7+ Unlimited Coupon",
    "세이버Z7+무제한 쿠폰"
  ],
  "尖锋Z7无限券": [
    "Saber Z7 unlimited coupons",
    "세이버Z7 무제한 쿠폰"
  ],
  "尖锋气球": [
    "Saber Balloon",
    "세이버 풍선"
  ],
  "尖锋红喷漆": [
    "Saber Red Paint",
    "세이버 레드 페인트"
  ],
  "尖锋红染色剂": [
    "Saber Red Dye",
    "세이버 레드 염색약"
  ],
  "尖锋部件 W": [
    "Saber Part W",
    "세이버파트 W"
  ],
  "尹茜茜": [
    "Yin Cici",
    "인시시"
  ],
  "尼欧": [
    "Neo",
    "네오"
  ],
  "尼欧护目镜": [
    "Neo Goggles",
    "네오 고글"
  ],
  "尼欧气球": [
    "Neo Balloon",
    "네오 풍선"
  ],
  "尼欧的幸运宝石": [
    "Neo’s Lucky Gem",
    "네오의 행운의 보석"
  ],
  "尼欧的幸运宝石气球": [
    "Neo’s Lucky Gem Balloon",
    "네오의 행운의 보석 풍선"
  ],
  "尼欧的漆黑齿轮": [
    "Neo’s Black Gear",
    "네오의 칠흑기어"
  ],
  "尼欧的粉色新款齿轮": [
    "Neo’s new pink gear",
    "네오의 새로운 핑크 기어"
  ],
  "尼欧的粉色新款齿轮气球": [
    "Neo’s new pink gear Balloon",
    "네오의 새로운 핑크기어가 풍선을 터뜨렸습니다."
  ],
  "尼欧的粉色补给齿轮": [
    "Neo’s Pink Supply Gear",
    "네오의 핑크색 보급기어"
  ],
  "尼欧的粉色补给齿轮气球": [
    "Neo’s Pink Supply Gear Balloon",
    "네오의 핑크색 보급장비가 풍선으로 떠오릅니다"
  ],
  "尼欧的紫色新款齿轮": [
    "Neo’s new purple gear",
    "네오의 새로운 보라색 기어"
  ],
  "尼欧的紫色新款齿轮气球": [
    "Neo’s new purple gear Balloon",
    "네오의 신형 보라색 기어 풍선"
  ],
  "尼欧的紫色补给齿轮": [
    "Neo’s Purple Supply Gear",
    "네오의 보라색 보급 기어"
  ],
  "尼欧的紫色补给齿轮气球": [
    "Neo’s Purple Supply Gear Balloon",
    "네오의 보라색 보급장비 풍선"
  ],
  "尼欧的红色新款齿轮": [
    "Neo’s new red gear",
    "네오의 새로운 레드기어"
  ],
  "尼欧的红色新款齿轮气球": [
    "Neo’s new red gear Balloon",
    "네오의 새로운 레드기어가 풍선으로 떠오릅니다"
  ],
  "尼欧的红色补给齿轮": [
    "Neo’s Red Supply Gear",
    "네오의 빨간색 보급기어"
  ],
  "尼欧的红色补给齿轮气球": [
    "Neo’s Red Supply Gear Balloon",
    "네오의 빨간 보급 기어 풍선"
  ],
  "尼欧的红色齿轮魔方": [
    "Neo’s Red Gear Cube",
    "네오의 레드 기어 큐브"
  ],
  "尼欧的绿色新款齿轮": [
    "Neo’s new green gear",
    "네오의 새로운 그린기어"
  ],
  "尼欧的绿色新款齿轮气球": [
    "Neo’s new green gear Balloon",
    "네오의 새로운 그린기어가 풍선으로 떠오릅니다."
  ],
  "尼欧的绿色补给齿轮": [
    "Neo’s Green Supply Gear",
    "네오의 녹색 보급 기어"
  ],
  "尼欧的绿色补给齿轮气球": [
    "Neo’s Green Supply Gear Balloon",
    "네오의 녹색보급기 풍선"
  ],
  "尼欧的荧光绿新款齿轮": [
    "Neo’s new fluorescent green gear",
    "네오의 새로운 형광그린 기어"
  ],
  "尼欧的荧光绿新款齿轮气球": [
    "Neo’s new fluorescent green gear Balloon",
    "네오의 새로운 형광그린 기어 풍선"
  ],
  "尼欧的荧光绿补给齿轮": [
    "Neo’s Fluorescent Green Supply Gear",
    "네오의 녹색 형광 보급 기어"
  ],
  "尼欧的荧光绿补给齿轮气球": [
    "Neo’s Fluorescent Green Supply Gear Balloon",
    "네오의 형광녹색 보급장비 풍선"
  ],
  "尼欧的荧光绿齿轮魔方": [
    "Neo’s Fluorescent Green Gear Cube",
    "네오의 형광녹색 기어 큐브"
  ],
  "尼欧的蓝色新款齿轮": [
    "Neo’s new blue gear",
    "네오의 새로운 블루기어"
  ],
  "尼欧的蓝色新款齿轮气球": [
    "Neo’s new blue gear Balloon",
    "네오의 새로운 블루기어가 풍선으로 떠오릅니다."
  ],
  "尼欧的蓝色补给齿轮": [
    "Neo’s Blue Supply Gear",
    "네오의 파란색 보급기어"
  ],
  "尼欧的蓝色补给齿轮气球": [
    "Neo’s Blue Supply Gear Balloon",
    "네오의 파란색 보급장비가 풍선으로 떠오릅니다"
  ],
  "尼欧的蓝色齿轮魔方": [
    "Neo’s Blue Gear Cube",
    "네오의 블루 기어 큐브"
  ],
  "尼欧的车辆优惠券": [
    "Neo’s Vehicle Coupon",
    "네오 차량쿠폰"
  ],
  "尼欧的黄色新款齿轮": [
    "Neo’s new yellow gear",
    "네오의 새로운 노란색 기어"
  ],
  "尼欧的黄色新款齿轮气球": [
    "Neo’s new yellow gear Balloon",
    "네오의 새로운 노란색 기어가 풍선으로 떠오릅니다."
  ],
  "尼欧的黄色补给齿轮": [
    "Neo’s Yellow Supply Gear",
    "네오의 노란색 보급 기어"
  ],
  "尼欧的黄色补给齿轮气球": [
    "Neo’s Yellow Supply Gear Balloon",
    "네오의 노란색 보급기 풍선"
  ],
  "尼欧的黑晶齿轮": [
    "Neo’s Black Crystal Gear",
    "네오의 흑결정 기어"
  ],
  "尼欧的齿轮魔方": [
    "Neo’s Gear Cube",
    "네오의 기어 큐브"
  ],
  "尼欧魔法头饰": [
    "Neo Magic Headband",
    "네오Magic 머리띠"
  ],
  "尼欧魔法手杖": [
    "Neo Magic Cane",
    "네오매직 지팡이"
  ],
  "尼福尔海姆箱": [
    "Niflheim Box",
    "니플하임 상자"
  ],
  "山东888车牌": [
    "Shandong 888 license plate",
    "산동 888 번호판"
  ],
  "山东竞速赛第一气球": [
    "Shandong Speed Race First Balloon",
    "산둥성 등급전No. 풍선 1개"
  ],
  "山东道具赛第一气球": [
    "Shandong Item Race First Balloon",
    "산동 아이템전No.1 풍선"
  ],
  "山竹果头饰": [
    "Mangosteen Headband",
    "망고스틴 머리띠"
  ],
  "山羊座气球": [
    "Capricorn Balloon",
    "염소자리 풍선"
  ],
  "山西888车牌": [
    "Shanxi 888 license plate",
    "산시 888 번호판"
  ],
  "巡逻艇 HT+": [
    "Patrol Boat HT+",
    "순찰선 HT+"
  ],
  "工业探索者 V1": [
    "Industrial Explorer V1",
    "산업용 익스플로러 V1"
  ],
  "工业进化者 V1": [
    "Industrial Evolver V1",
    "인더스트리얼 에볼버 V1"
  ],
  "工具锤手杖": [
    "Tool Hammer Cane",
    "도구 망치 지팡이"
  ],
  "工厂主题气球": [
    "Factory Theme Balloon",
    "공장 테마 풍선"
  ],
  "工厂服饰": [
    "Factory Clothing",
    "공장 의류"
  ],
  "工厂车牌": [
    "Factory License Plate",
    "공장 번호판"
  ],
  "工头修理箱": [
    "Foreman Repair Box",
    "감독 수리 상자"
  ],
  "工程帽气球": [
    "Engineering Hat Balloon",
    "공학모자 풍선"
  ],
  "工程车 HT-R": [
    "Construction Vehicle HT-R",
    "건설차량 HT-R"
  ],
  "工程车 PRO": [
    "Construction Vehicle PRO",
    "건설 차량 PRO"
  ],
  "工程车 PRO特别版": [
    "Construction Vehicle PRO Special Edition",
    "건설 차량 PRO 스페셜 에디션"
  ],
  "左右箭头": [
    "Left and right arrows",
    "왼쪽 및 오른쪽 화살표"
  ],
  "巧克力宝石": [
    "Chocolate Gem",
    "초콜릿 보석"
  ],
  "巧克力曲奇头饰": [
    "Chocolate Cookie Headband",
    "초콜릿 쿠키 머리띠"
  ],
  "巧克力松饼气球": [
    "Chocolate Waffle Balloon",
    "초콜릿 와플 풍선"
  ],
  "巧克力棒棒糖": [
    "Chocolate Lollipop",
    "초콜릿 롤리팝"
  ],
  "巧克力棒棒糖 9": [
    "Chocolate Lollipop 9",
    "초콜릿 롤리팝 9"
  ],
  "巧克力蛋筒气球": [
    "Chocolate Cone Balloon",
    "초콜릿콘 풍선"
  ],
  "巧克力蛋糕气球": [
    "Chocolate Cake Balloon",
    "초콜릿케이크 풍선"
  ],
  "巧克力雪糕头饰": [
    "Chocolate Ice Cream Headband",
    "초콜릿 아이스크림 머리띠"
  ],
  "巧克力饼干气球": [
    "Chocolate Cookie Balloon",
    "초콜릿 쿠키 풍선"
  ],
  "巨人 V1": [
    "Giant V1",
    "자이언트 V1"
  ],
  "巨人气球": [
    "Giant Balloon",
    "거대 풍선"
  ],
  "巨兽 X": [
    "Behemoth X",
    "베헤모스X"
  ],
  "巨兽 X卡片": [
    "Behemoth X Card",
    "베헤모스 X 카드"
  ],
  "巨兽 迅": [
    "Behemoth XUN",
    "베헤모스 XUN"
  ],
  "巨兽之爪手杖": [
    "Behemoth Claw Cane",
    "거수 발톱 지팡이"
  ],
  "巨兽头饰": [
    "Behemoth Headband",
    "Behemoth 머리띠"
  ],
  "巨兽手杖": [
    "Behemoth Cane",
    "빅비스트 지팡이"
  ],
  "巨兽护目镜": [
    "Behemoth Goggles",
    "베헤모스 고글"
  ],
  "巨兽炫光": [
    "Behemoth Aura",
    "빅 비스트 오라"
  ],
  "巨型香蕉头饰": [
    "Giant Banana Headband",
    "자이언트 바나나 머리띠"
  ],
  "巨型香蕉气球": [
    "Giant Banana Balloon",
    "자이언트 바나나 풍선"
  ],
  "巨型鲫鱼饼箱": [
    "Giant crucian carp cake box",
    "대왕붕어 케이크 상자"
  ],
  "巨型鳐鱼": [
    "Giant Ray",
    "자이언트 가오리"
  ],
  "巨蟹座气球": [
    "Cancer Balloon",
    "암 풍선"
  ],
  "巨蟹座葱头": [
    "Cancer Ethen",
    "게자리 에띠"
  ],
  "巨蟹座葱头气球": [
    "Cancer Ethen Balloon",
    "게자리 에띠 풍선"
  ],
  "巴拉德 Z7": [
    "Ballard Z7",
    "발라드 Z7"
  ],
  "巴拉德 Z7折扣券": [
    "Ballard Z7 Discount Coupon",
    "Ballard Z7 할인 쿠폰"
  ],
  "巴西宝石": [
    "Brazilian Gem",
    "브라질 보석"
  ],
  "巴西烤肉头饰": [
    "Brazilian Barbecue Headband",
    "브라질 바비큐 머리띠"
  ],
  "布": [
    "Cloth",
    "천"
  ],
  "布丁狗伙伴气球": [
    "Pudding Dog Companion Balloon",
    "푸딩견 동반자 풍선"
  ],
  "布丁狗气球": [
    "Pudding Dog Balloon",
    "푸딩개 풍선"
  ],
  "布头饰": [
    "Bu Headband",
    "부 머리띠"
  ],
  "布宝石": [
    "Cloth Gem",
    "천 보석"
  ],
  "布气球": [
    "Paper Balloon",
    "보 풍선"
  ],
  "布硬币": [
    "Cloth Coin",
    "천 동전"
  ],
  "布莱恩": [
    "Brian",
    "브라이언"
  ],
  "布莱恩手铐手杖": [
    "Brian Handcuffs Cane",
    "브라이언수갑 지팡이"
  ],
  "布蕾": [
    "Bree",
    "브리"
  ],
  "布蕾气球": [
    "Brulee Balloon",
    "브륄레 풍선"
  ],
  "布谷布谷 9": [
    "Cuckoo Cuckoo 9",
    "뻐꾸기 뻐꾸기 9"
  ],
  "希腊宝石": [
    "Greek Gemstone",
    "그리스 원석"
  ],
  "帕恰狗气球": [
    "Pacha Dog Balloon",
    "파차개 풍선"
  ],
  "帕拉丁": [
    "Paladin",
    "팔라딘"
  ],
  "帕拉丁皮蛋": [
    "Paladin Dao",
    "팔라딘다오"
  ],
  "帕特农神庙头饰": [
    "Parthenon Headband",
    "파르테논 신전 머리띠"
  ],
  "帝国金喷漆": [
    "Empire Gold Paint",
    "제국 골드 페인트"
  ],
  "帝国金染色剂": [
    "Imperial Gold Dye",
    "Empire Gold 염색약"
  ],
  "帝王 HT": [
    "Emperor HT",
    "황제HT"
  ],
  "帝王HT无限券": [
    "Emperor HT Unlimited Coupon",
    "Emperor HT 무제한 쿠폰"
  ],
  "帝王敞篷跑车": [
    "Imperial Roadster",
    "임페리얼 로드스터"
  ],
  "帝王气球": [
    "Emperor Balloon",
    "풍선황제"
  ],
  "帝王车牌": [
    "Emperor license plate",
    "황제 번호판"
  ],
  "帝王阿哥": [
    "Emperor Ago",
    "황제아거"
  ],
  "平安符手杖": [
    "Safety Talisman Cane",
    "안전부적 지팡이"
  ],
  "平底锅头饰": [
    "Pan Headband",
    "프라이팬 머리띠"
  ],
  "平底锅手杖": [
    "Pan Cane",
    "프라이팬 지팡이"
  ],
  "年老的魔鬼鱼": [
    "Old Manta Ray",
    "늙은 쥐가오리"
  ],
  "年轻的鲤鱼": [
    "Young carp",
    "어린 잉어"
  ],
  "幸福雏菊": [
    "Happiness Daisy",
    "행복 데이지"
  ],
  "幸福雏菊头饰": [
    "Happiness Daisy Headband",
    "Happiness Daisy 머리띠"
  ],
  "幸福雏菊气球": [
    "Happiness Daisy Balloon",
    "행복데이지 풍선"
  ],
  "幸福雏菊车PRO": [
    "Happiness Daisy Car PRO",
    "행복 데이지 자동차 PRO"
  ],
  "幸运+宝石": [
    "Lucky+Gem",
    "럭키+젬"
  ],
  "幸运888宝石": [
    "Lucky 888 Gem",
    "럭키 888 보석"
  ],
  "幸运888酷币袋": [
    "Lucky 888K-Coin Bag",
    "럭키 888K 코인 가방"
  ],
  "幸运VIP卡": [
    "Lucky VIP Card",
    "럭키 VIP 카드"
  ],
  "幸运卡片": [
    "Lucky Card",
    "럭키카드"
  ],
  "幸运宝石": [
    "Lucky Gem",
    "행운의 보석"
  ],
  "幸运宠物兑换券": [
    "Lucky Pet Voucher",
    "럭키 펫 바우처"
  ],
  "幸运对戒": [
    "Lucky Ring",
    "행운의 반지"
  ],
  "幸运小锅": [
    "Lucky Pot",
    "럭키팟"
  ],
  "幸运彩色龙宝石": [
    "Lucky Color Dragon Gem",
    "럭키 컬러 드래곤 젬"
  ],
  "幸运彩色龙宝石气球": [
    "Lucky Colorful Dragon Gem Balloon",
    "행운의 컬러 드래곤 보석 풍선"
  ],
  "幸运彩虹盒": [
    "Lucky Rainbow Box",
    "행운의 무지개 상자"
  ],
  "幸运手套": [
    "Lucky Gloves",
    "행운의 장갑"
  ],
  "幸运木气球": [
    "Lucky Wood Balloon",
    "럭키우드 풍선"
  ],
  "幸运橙色龙宝石": [
    "Lucky Orange Dragon Gem",
    "럭키 오렌지 드래곤 젬"
  ],
  "幸运橙色龙宝石气球": [
    "Lucky Orange Dragon Gem Balloon",
    "럭키 오렌지 드래곤 보석 풍선"
  ],
  "幸运气球": [
    "Lucky Balloon",
    "행운의 풍선"
  ],
  "幸运浇水壶": [
    "Lucky Watering Kettle",
    "행운의 물 주전자"
  ],
  "幸运火柴": [
    "Lucky Match",
    "럭키 매치"
  ],
  "幸运玫瑰糖果": [
    "Lucky Rose Candy",
    "럭키 로즈 캔디"
  ],
  "幸运珠宝": [
    "Lucky Jewelry",
    "럭키 주얼리"
  ],
  "幸运白色宝石": [
    "Lucky White Gemstone",
    "럭키 화이트 젬스톤"
  ],
  "幸运石板": [
    "Lucky Slate",
    "럭키 슬레이트"
  ],
  "幸运祈福信封": [
    "Lucky Prayer Envelope",
    "행운의 기도봉투"
  ],
  "幸运神龙": [
    "Lucky Dragon",
    "럭키 드래곤"
  ],
  "幸运福锤": [
    "Lucky Hammer",
    "럭키 해머"
  ],
  "幸运箱": [
    "Lucky Box",
    "럭키박스"
  ],
  "幸运粉色龙宝石": [
    "Lucky Pink Dragon Gem",
    "럭키 핑크 드래곤 젬"
  ],
  "幸运粉色龙宝石气球": [
    "Lucky Pink Dragon Gem Balloon",
    "럭키 핑크 드래곤 젬 풍선"
  ],
  "幸运紫色龙宝石": [
    "Lucky Purple Dragon Gem",
    "럭키 퍼플 드래곤 젬"
  ],
  "幸运紫色龙宝石气球": [
    "Lucky Purple Dragon Gem Balloon",
    "럭키 퍼플 드래곤 젬 풍선"
  ],
  "幸运红星宝石": [
    "Lucky Red Star Gemstone",
    "럭키 레드 스타 젬스톤"
  ],
  "幸运红星宝石气球": [
    "Lucky Red Star Gem Balloon",
    "럭키 레드 스타 젬 풍선"
  ],
  "幸运红色宝石": [
    "Lucky Red Gemstone",
    "럭키 레드 젬스톤"
  ],
  "幸运绿色宝石": [
    "Lucky Green Gemstone",
    "럭키 그린 젬스톤"
  ],
  "幸运绿色宝石气球": [
    "Lucky Green Gem Balloon",
    "럭키 그린 젬스톤 풍선"
  ],
  "幸运草啵啵 HT": [
    "Clover Bobo HT",
    "클로버 보보 HT"
  ],
  "幸运蓝色宝石": [
    "Lucky Blue Gemstone",
    "럭키 블루 젬스톤"
  ],
  "幸运蓝色宝石气球": [
    "Lucky Blue Gem Balloon",
    "럭키 블루 젬스톤 풍선"
  ],
  "幸运藏宝图": [
    "Lucky Treasure Map",
    "행운의 보물 지도"
  ],
  "幸运藏宝图气球": [
    "Lucky Treasure Map Balloon",
    "행운의 보물지도 풍선"
  ],
  "幸运角色兑换券": [
    "Lucky Character Exchange Coupon",
    "행운의 캐릭터 교환권"
  ],
  "幸运车胎": [
    "Lucky Tire",
    "럭키 타이어"
  ],
  "幸运酷币": [
    "Lucky K-Coin",
    "럭키K코인"
  ],
  "幸运金卡": [
    "Lucky Gold Card",
    "럭키 골드 카드"
  ],
  "幸运金色星星宝石": [
    "Lucky Golden Star Gemstone",
    "럭키 골든 스타 원석"
  ],
  "幸运金色星星宝石气球": [
    "Lucky Golden Star Gem Balloon",
    "행운의 황금별 원석 풍선"
  ],
  "幸运银色龙宝石": [
    "Lucky Silver Dragon Gemstone",
    "럭키 실버 드래곤 보석"
  ],
  "幸运银色龙宝石气球": [
    "Lucky Silver Dragon Gem Balloon",
    "럭키 실버 드래곤 보석 풍선"
  ],
  "幸运青团": [
    "Lucky Youth League",
    "행운청년연맹"
  ],
  "幸运青团蒸笼": [
    "Lucky Youth Steamer",
    "행운의 청춘 스티머"
  ],
  "幸运飞行宠物兑换券": [
    "Lucky Flying Pet Exchange Coupon",
    "행운의 비행펫 교환권"
  ],
  "幸运饼": [
    "Fortune Cookie",
    "포춘쿠키"
  ],
  "幸运魔力箱": [
    "Lucky Magic Box",
    "행운의 마법 상자"
  ],
  "幸运黄金宝石": [
    "Lucky Gold Gemstone",
    "행운의 금 보석"
  ],
  "幸运黄金气球": [
    "Lucky Gold Balloon",
    "럭키 골드 풍선"
  ],
  "幸运黑色宝石": [
    "Lucky Black Gemstone",
    "럭키 블랙 젬스톤"
  ],
  "幸运齿轮碎片": [
    "Lucky Gear Fragment",
    "행운의 장비 조각"
  ],
  "幻彩护目镜 粉色款": [
    "Fantasy Goggles Pink Model",
    "심포니 고글 핑크"
  ],
  "幻彩护目镜 紫色款": [
    "Symphony Goggles Purple Style",
    "일루젼 고글 퍼플스타일"
  ],
  "幻彩护目镜绿色款": [
    "Symphony Goggles Green Model",
    "심포니 고글그린모델"
  ],
  "幻彩炫光": [
    "Iridescent Aura",
    "무지갯빛 오라"
  ],
  "幻彩礼弹": [
    "Fantasy gift bomb",
    "판타지 선물 폭탄"
  ],
  "幻影 HT+": [
    "Phantom HT+",
    "팬텀 HT+"
  ],
  "幻影 V1": [
    "Phantom V1",
    "팬텀 V1"
  ],
  "幻影 Z7": [
    "Phantom Z7",
    "팬텀 Z7"
  ],
  "幻影 Z7情侣版": [
    "Phantom Z7 Couple Edition",
    "팬텀 Z7 커플 에디션"
  ],
  "幻影SR": [
    "Phantom SR",
    "팬텀 SR"
  ],
  "幻目镜": [
    "Phantom Eyepiece",
    "팬텀 아이피스"
  ],
  "幻粉护目镜": [
    "Pink Goggles",
    "팬텀핑크 고글"
  ],
  "幻翼SR": [
    "Phantom SR",
    "팬텀 SR"
  ],
  "幻翼SR无限券": [
    "Phantom SR unlimited coupons",
    "팬텀 SR 무제한 쿠폰"
  ],
  "幼苗": [
    "Seedlings",
    "모종"
  ],
  "幼苗2阶段": [
    "Seedling Stage 2",
    "모종 2단계"
  ],
  "幼苗3阶段": [
    "Seedling Stage 3",
    "모종 3단계"
  ],
  "幼苗盒": [
    "Seedling Box",
    "모종 상자"
  ],
  "幼苗符文": [
    "Seedling Rune",
    "묘목 룬"
  ],
  "幼苗鱼饵": [
    "Fryling Bait",
    "튀김 미끼"
  ],
  "幼虫手杖": [
    "Larva Cane",
    "애벌레 지팡이"
  ],
  "幼虫气球": [
    "Larva Balloon",
    "애벌레 풍선"
  ],
  "幽灵头饰": [
    "Ghost Headband",
    "유령 머리띠"
  ],
  "幽灵宝宝": [
    "Ghost Bazzi",
    "고스트배찌"
  ],
  "幽灵小镇南瓜大作战主题气球": [
    "Ghost Town Pumpkin Battle Theme Balloon",
    "고스트 타운 호박 배틀 테마 풍선"
  ],
  "幽灵手杖": [
    "Ghost Cane",
    "고스트 지팡이"
  ],
  "幽灵护目镜": [
    "Ghost Goggles",
    "유령 고글"
  ],
  "幽灵敞篷跑车": [
    "Wraith Roadster",
    "레이스 로드스터"
  ],
  "幽灵气球": [
    "Ghost Balloon",
    "귀신 풍선"
  ],
  "幽灵炫光": [
    "Ghost Aura",
    "유령 오라"
  ],
  "幽灵炭灰喷漆": [
    "Ghost Charcoal Paint",
    "귀신숯재 페인트"
  ],
  "幽灵炭灰染色剂": [
    "Ghost Charcoal Dye",
    "귀신숯재 염색약"
  ],
  "幽灵车手手杖": [
    "Ghost Racer Cane",
    "유령 각 지팡이"
  ],
  "幽灵车手护目镜": [
    "Ghost Racer Goggles",
    "유령 대응 고글"
  ],
  "幽灵车手气球": [
    "Ghost Racer Balloon",
    "유령 군대 풍선"
  ],
  "幽灵闪电侠PRO": [
    "Ghost Flash PRO",
    "고스트 플래시 PRO"
  ],
  "幽灵青色喷漆": [
    "Ghost Cyan Paint",
    "고스트 시안 페인트"
  ],
  "幽灵青色染色剂": [
    "Ghost Cyan Dye",
    "고스트 시안 염색약"
  ],
  "幽灵面具": [
    "Ghost Mask",
    "유령 가면"
  ],
  "幽蓝棉麻头饰": [
    "Blue cotton and linen Headband",
    "짙은 파랑 면마 머리띠"
  ],
  "广东888车牌": [
    "Guangdong 888 license plate",
    "광동 888 번호판"
  ],
  "广东省第一气球": [
    "The No. 1 Balloon in Guangdong Province",
    "광둥성 1위 풍선"
  ],
  "广西888车牌": [
    "Guangxi 888 license plate",
    "광시 888 번호판"
  ],
  "庆典爆竹": [
    "Celebration Firecrackers",
    "축하 폭죽"
  ],
  "庆生面": [
    "Birthday noodles",
    "생일 국수"
  ],
  "庆生面 V1": [
    "Birthday noodles V1",
    "생일 국수 V1"
  ],
  "庆生面头饰": [
    "Birthday noodles Headband",
    "생일 국수 머리띠"
  ],
  "庆生面手杖": [
    "Birthday Noodle Cane",
    "축하국수 지팡이"
  ],
  "庆生面气球": [
    "Birthday Noodle Balloon",
    "생일 국수 풍선"
  ],
  "庆生面车牌": [
    "Birthday noodles license plate",
    "생일 국수 번호판"
  ],
  "庆祝爆竹": [
    "Celebration Firecrackers",
    "축하 폭죽"
  ],
  "康乃馨手杖": [
    "Carnation Cane",
    "카네이션 지팡이"
  ],
  "康乃馨气球": [
    "Carnation Balloon",
    "카네이션 풍선"
  ],
  "延时沙漏(10天)": [
    "Delayed hourglass (10 days)",
    "지연된 모래시계(10일)"
  ],
  "延时沙漏(30天)": [
    "Delayed hourglass (30 days)",
    "지연된 모래시계(30일)"
  ],
  "延时沙漏(365天)": [
    "Delayed hourglass (365 days)",
    "지연된 모래시계(365일)"
  ],
  "引擎宝石": [
    "Engine Gem",
    "엔진 보석"
  ],
  "张飞": [
    "Zhang Fei",
    "장비"
  ],
  "张飞 더미": [
    "Zhang Fei Dummy",
    "장비 더미"
  ],
  "张飞宝石": [
    "Zhang Fei Gem",
    "장비 보석"
  ],
  "张飞益德": [
    "Zhang Fei Yide",
    "장비 익덕"
  ],
  "弩车 X": [
    "Ballista X",
    "발리스타X"
  ],
  "彩心炫光": [
    "Rainbow Heart Aura",
    "무지개 하트 오라"
  ],
  "彩色手套宝石": [
    "Colored Glove Gem",
    "무지개장갑 제나"
  ],
  "彩色手套礼盒": [
    "Colored Gloves Gift Box",
    "컬러 장갑 선물 상자"
  ],
  "彩色齿轮": [
    "Colored Gears",
    "컬러 기어"
  ],
  "彩色齿轮VIP": [
    "Colored Gear VIP",
    "컬러드기어 VIP"
  ],
  "彩色齿轮底座": [
    "Colored Gear Base",
    "컬러 기어 베이스"
  ],
  "彩色齿轮底座VIP": [
    "Colored Gear Base VIP",
    "컬러드 기어 베이스 VIP"
  ],
  "彩虹印迹": [
    "Rainbow Skid Mark",
    "Rainbow스키드 마크"
  ],
  "彩虹宝石": [
    "Rainbow Gem",
    "무지개 보석"
  ],
  "彩虹手套气球": [
    "Rainbow Glove Balloon",
    "무지개장갑 풍선"
  ],
  "彩虹水气球": [
    "Rainbow Water Balloon",
    "레인보우워터 풍선"
  ],
  "彩虹盒": [
    "Rainbow Box",
    "무지개 상자"
  ],
  "彩虹粉笔手杖": [
    "Rainbow Chalk Cane",
    "무지개 분필 지팡이"
  ],
  "彩蛋之匙": [
    "Easter Egg Key",
    "이스터 달걀 열쇠"
  ],
  "彩蛋密钥": [
    "Easter Egg Key",
    "부활절 달걀 열쇠"
  ],
  "影刺 HT+": [
    "Shadow Thorn HT+",
    "그림자 가시 HT+"
  ],
  "影刺Z7": [
    "Shadowthorn Z7",
    "섀도손 Z7"
  ],
  "心动季节护目镜": [
    "Heart Season Goggles",
    "심쿵의 계절 고글"
  ],
  "心形印迹": [
    "Heart Skid Mark",
    "하트모양 스키드 마크"
  ],
  "心形气球": [
    "Heart Balloon",
    "하트 모양 풍선"
  ],
  "心形气球炫光": [
    "Heart Balloon Aura",
    "하트 모양의 풍선 오라"
  ],
  "心形白金头饰": [
    "Heart Shaped Platinum Headband",
    "하트 모양의 화이트 골드 머리띠"
  ],
  "心心头饰": [
    "Xinxin Headband",
    "심심 머리띠"
  ],
  "心心相印车牌": [
    "Heart-to-heart license plate",
    "심쿵 번호판"
  ],
  "心心相映护目镜": [
    "Heart-to-heart Goggles",
    "마음을 담아 고글"
  ],
  "心愿印迹兑换券": [
    "Wish Skid Mark Voucher",
    "Wish 염드 마크교환권"
  ],
  "心愿宠物兑换券": [
    "Wish Pet Voucher",
    "Wish 애완동물 바우처"
  ],
  "心愿小屋背景兑换券": [
    "Wish Room Background Voucher",
    "Wish 마이룸 배경교환권"
  ],
  "心愿服饰兑换券": [
    "Wish Clothing Voucher",
    "Wish 의류 상품권"
  ],
  "心愿炫光兑换券": [
    "Wish Aura Voucher",
    "소원 오라 교환권"
  ],
  "心愿精粹": [
    "The essence of your wish",
    "소원의 본질"
  ],
  "心愿角色兑换券": [
    "Wish Character Exchange Coupon",
    "Wish 캐릭터 교환권"
  ],
  "心愿飞行宠物兑换券": [
    "Wish Flying Pet Voucher",
    "Wish 플라잉 펫 바우처"
  ],
  "心相印护目镜": [
    "Heart-to-Heart Goggles",
    "이심전심 고글"
  ],
  "心相印气球": [
    "Heart-to-Heart Balloon",
    "이심전심 풍선"
  ],
  "心跳护目镜": [
    "Heartbeat Goggles",
    "하트비트 고글"
  ],
  "心连心护目镜": [
    "Heart to Heart Goggles",
    "Heart to Heart 고글"
  ],
  "必杀手里剑头饰": [
    "Must Killer Riken Headband",
    "필살 수리검 머리띠"
  ],
  "必杀技箱子": [
    "Nirvana Box",
    "너바나 박스"
  ],
  "必杀炸弹手杖": [
    "The sure-kill bomb Cane",
    "필살 폭탄 지팡이"
  ],
  "忠诚向日葵": [
    "Loyalty Sunflower",
    "충성 해바라기"
  ],
  "忠诚向日葵头饰": [
    "Loyal Sunflower Headband",
    "충성해바라기 머리띠"
  ],
  "忠诚向日葵气球": [
    "Loyal Sunflower Balloon",
    "충성해바라기 풍선"
  ],
  "忠诚向日葵车PRO": [
    "Loyalty Sunflower Car PRO",
    "충성도 해바라기 자동차 PRO"
  ],
  "快乐兔": [
    "Happy Rabbit",
    "행복한 토끼"
  ],
  "快乐的爱心囍手杖": [
    "Joyful Double Happiness Heart Cane",
    "행복한 쌍희 하트 지팡이"
  ],
  "快艇SR": [
    "Speed Boat SR",
    "쾌속정 SR"
  ],
  "快递盒": [
    "Express box",
    "익스프레스 박스"
  ],
  "快递盒气球": [
    "Express Box Balloon",
    "특급상자 풍선"
  ],
  "怀旧八音盒": [
    "Nostalgic Music Box",
    "그리운 오르골"
  ],
  "怀旧头饰箱": [
    "Nostalgia Headband Box",
    "그리운 귀걸이 상자"
  ],
  "怀旧宠物箱": [
    "Nostalgic pet box",
    "그리운 애완동물 상자"
  ],
  "怀旧气球箱": [
    "Nostalgic Balloon Box",
    "그리운 풍선 상자"
  ],
  "怀旧炫光箱": [
    "Nostalgic Aura Box",
    "그리운 오라 상자"
  ],
  "怀旧终极车自选优惠券": [
    "Nostalgic Ultimate Car Custom Coupon",
    "그리운 얼티밋 카 커스텀 쿠폰"
  ],
  "怀旧终极车自选券": [
    "Nostalgic Ultimate Car Voucher",
    "그리운 얼티밋 자동차 바우처"
  ],
  "怀旧车辆之匙": [
    "Key to Nostalgic Vehicles",
    "향수를 불러일으키는 차량의 핵심"
  ],
  "怀旧风车": [
    "Nostalgic Windmill",
    "그리운 풍차"
  ],
  "怀表": [
    "Pocket watch",
    "회중시계"
  ],
  "怀表气球": [
    "Pocket Watch Balloon",
    "회중시계 풍선"
  ],
  "怀表碎片": [
    "Pocket watch fragment",
    "회중시계 조각"
  ],
  "怀表车牌": [
    "Pocket watch license plate",
    "회중시계 번호판"
  ],
  "怒-表情气球": [
    "Angry-Emoji Balloon",
    "화난 표정 풍선"
  ],
  "思念波斯菊": [
    "Missing Cosmos",
    "사라진 코스모스"
  ],
  "思念波斯菊头饰": [
    "Missing Cosmos Headband",
    "Missing Cosmos 머리띠"
  ],
  "思念波斯菊气球": [
    "Missing Cosmos Balloon",
    "사라진 코스모스 풍선"
  ],
  "思念波斯菊车PRO": [
    "Miss Cosmos Car PRO",
    "미스 코스모스 자동차 PRO"
  ],
  "急救箱气球": [
    "First Aid Kit Balloon",
    "구급상자 풍선"
  ],
  "怪熊宝宝盒": [
    "Monster Bear Bazzi Box",
    "이상한 곰 배찌 상자"
  ],
  "怪熊皮蛋盒": [
    "Strange Bear Dao Box",
    "이상한 곰 다오 상자"
  ],
  "怪物 9": [
    "Monster 9",
    "몬스터 9"
  ],
  "怪物 HT+": [
    "Monster HT+",
    "몬스터HT+"
  ],
  "怪物 V1": [
    "Monster V1",
    "몬스터 V1"
  ],
  "怪物 X": [
    "Monster X",
    "몬스터 X"
  ],
  "怪盗考拉": [
    "Phantom Thief Koala",
    "괴도코알라"
  ],
  "恐怖三角龙 9": [
    "Scary Triceratops 9",
    "무서운 트리케라톱스 9"
  ],
  "恐怖的魔鬼鱼": [
    "The scary devil fish",
    "무서운 악마 물고기"
  ],
  "恐怖骷髅气球": [
    "Scary Skeleton Balloon",
    "무서운 해골 풍선"
  ],
  "恐龙蛋": [
    "Dinosaur Egg",
    "공룡계란"
  ],
  "恐龙蛋手杖": [
    "Dinosaur Egg Cane",
    "공룡EGGS 지팡이"
  ],
  "恶灵战车 HT+": [
    "Evil Chariot HT+",
    "사악한 전차 HT+"
  ],
  "恶魔之石": [
    "Demon Stone",
    "악마석"
  ],
  "恶魔契约炫光": [
    "Devil Contract Aura",
    "악마의 계약 오라"
  ],
  "恶魔的诱惑 9": [
    "Devil’s Temptation 9",
    "악마의 유혹 9"
  ],
  "恶魔翅膀": [
    "Devil Wings",
    "악마의 날개"
  ],
  "恶魔阿哥": [
    "Devil Ago",
    "악마아거"
  ],
  "恶魔阿哥气球": [
    "Demon Ago Balloon",
    "Devil아거 풍선"
  ],
  "悟空贺岁版": [
    "Wukong New Year Edition",
    "오공 신년 에디션"
  ],
  "悟能胖墩": [
    "Wuneng Kephi",
    "우능케피"
  ],
  "情书": [
    "Love Letter",
    "러브레터"
  ],
  "情人节头饰": [
    "Valentine's Day Headband",
    "Valentine's Day 머리띠"
  ],
  "情人节气球": [
    "Valentine's Day Balloon",
    "발렌타인데이 풍선"
  ],
  "情人节礼盒": [
    "Valentine’s Day Gift Box",
    "발렌타인 데이 선물 상자"
  ],
  "情侣保安帽": [
    "Couple security hat",
    "커플보안모자"
  ],
  "情侣信物": [
    "Couple token",
    "커플 토큰"
  ],
  "情侣升级卡": [
    "Couple Upgrade Card",
    "커플 업그레이드 카드"
  ],
  "情侣头饰": [
    "Couple Headband",
    "커플 머리띠"
  ],
  "情侣对戒": [
    "Couple rings",
    "커플링"
  ],
  "情侣小屋": [
    "Couple’s Cabin",
    "커플의 오두막"
  ],
  "情侣心宝石气球": [
    "Couple Heart Gem Balloon",
    "커플 하트보석 풍선"
  ],
  "情侣戒指头饰": [
    "Couple Ring Headband",
    "커플반지 머리띠"
  ],
  "情侣春游帽": [
    "Couple spring outing hat",
    "커플봄나들이모자"
  ],
  "情侣派对护目镜": [
    "Couple Party Goggles",
    "커플파티 고글"
  ],
  "情侣的象征手杖": [
    "Cane, the symbol of lovers",
    "연인의 상징 지팡이"
  ],
  "情侣车自选券": [
    "Couple car optional coupon",
    "커플카 옵션쿠폰"
  ],
  "情定礼盒": [
    "Love gift box",
    "사랑의 선물 상자"
  ],
  "情比金坚": [
    "Love is stronger than gold",
    "사랑은 금보다 강하다"
  ],
  "惊小天": [
    "Jing Xiaotian",
    "징 샤오티안"
  ],
  "惊破天": [
    "Galvatron",
    "갈바트론"
  ],
  "惊破天头饰": [
    "Galvatron Headband",
    "갈바트론 머리띠"
  ],
  "惊破天手杖": [
    "Galvatron Cane",
    "갈바트론 지팡이"
  ],
  "惊破天气球": [
    "Galvatron Balloon",
    "갈바트론 풍선"
  ],
  "意大利宝石": [
    "Italian Gemstone",
    "이탈리아 보석"
  ],
  "愚人节卡片": [
    "April Fools Day Card",
    "만우절 카드"
  ],
  "愚人节手棒": [
    "April Fool’s Day Stick",
    "만우절 스틱"
  ],
  "愚人节礼盒": [
    "April Fool’s Day Gift Box",
    "만우절 선물상자"
  ],
  "愚宝石": [
    "Foolish Gem",
    "바보같은 보석"
  ],
  "愤怒的蛟龙": [
    "Angry Dragon",
    "화난 드래곤"
  ],
  "懒羊羊 Z7": [
    "Paddi Z7",
    "나양양 Z7"
  ],
  "懒羊羊宠物": [
    "Paddi Pet",
    "나양양애완동물"
  ],
  "懒羊羊手杖": [
    "Paddi Cane",
    "나양양 지팡이"
  ],
  "戏剧假面": [
    "Drama Mask",
    "드라마 마스크"
  ],
  "成就头饰": [
    "Achievements Headband",
    "업적 머리띠"
  ],
  "成就气球": [
    "Achievement Balloon",
    "성취 풍선"
  ],
  "成年蛟龙": [
    "Adult dragon",
    "성인용"
  ],
  "成年鲫鱼": [
    "Adult crucian carp",
    "성체 붕어"
  ],
  "我是冠军车牌": [
    "I am the champion license plate",
    "나는 챔피언 번호판이다"
  ],
  "我的舞台小屋背景": [
    "My Stage Room Background",
    "내 무대마이룸 배경"
  ],
  "战地赛车气球": [
    "Battlefield Racing Balloon",
    "Battlefield Racing 풍선"
  ],
  "战斗箱": [
    "Battle Box",
    "배틀 박스"
  ],
  "战术板头饰": [
    "Tactical Board Headband",
    "전술보드 머리띠"
  ],
  "战术板气球": [
    "Tactical Board Balloon",
    "택티컬 보드 풍선"
  ],
  "战略补给箱B": [
    "Strategic Supply Box B",
    "전략 보급 상자 B"
  ],
  "战略补给箱C": [
    "Strategic Supply Box C",
    "전략 보급 상자 C"
  ],
  "扇子手杖": [
    "Fan Cane",
    "부채 지팡이"
  ],
  "手套跳跃卡片": [
    "Glove Jump Card",
    "장갑 점프 카드"
  ],
  "手工曲奇炫光": [
    "Handmade Cookies Aura",
    "수제쿠키 오라"
  ],
  "手工曲奇盒": [
    "Handmade Cookie Box",
    "수제 쿠키 상자"
  ],
  "手掌头饰": [
    "Palm Headband",
    "손바닥 머리띠"
  ],
  "手电筒手杖": [
    "Flashlight Cane",
    "손전등 지팡이"
  ],
  "手里剑头饰": [
    "Shuriken Headband",
    "수리검 머리띠"
  ],
  "手里剑手杖": [
    "Shuriken Cane",
    "슈리켄 지팡이"
  ],
  "手里剑护目镜": [
    "Shuriken Goggles",
    "슈리켄 고글"
  ],
  "手里剑炫光": [
    "Shuriken Aura",
    "슈리켄 오라"
  ],
  "手里剑飞行宠物": [
    "Shuriken Flying Pet",
    "수리검 비행 애완동물"
  ],
  "扑克兔宝宝": [
    "Bazzi the Poker Rabbit",
    "포커래빗배찌"
  ],
  "扑克兔皮蛋": [
    "Poker Rabbit Dao",
    "포커래빗다오"
  ],
  "扑克印迹": [
    "Poker Skid Mark",
    "Poker스키드 마크"
  ],
  "扑克小屋背景": [
    "Poker Room Background",
    "포커마이룸 배경"
  ],
  "扑克气球": [
    "Poker Balloon",
    "포커 풍선"
  ],
  "扑克炫光": [
    "Poker Aura",
    "포커 오라"
  ],
  "打神鞭手杖": [
    "God-Striking Whip Cane",
    "타신편 지팡이"
  ],
  "托尔": [
    "Thor",
    "토르"
  ],
  "托尔护目镜": [
    "Thor Goggles",
    "토르 고글"
  ],
  "托尔气球": [
    "Thor Balloon",
    "토르 풍선"
  ],
  "托尔炫光": [
    "Thor Aura",
    "토르 오라"
  ],
  "扫帚手杖": [
    "Broom Cane",
    "빗자루 지팡이"
  ],
  "扫把 9": [
    "Broom 9",
    "빗자루 9"
  ],
  "扫除工具箱": [
    "Cleaning Toolbox",
    "도구 상자 청소"
  ],
  "扳手": [
    "Wrench",
    "렌치"
  ],
  "扳手头饰": [
    "Wrench Headband",
    "렌치 머리띠"
  ],
  "投石车 HT+": [
    "Catapult HT+",
    "캐터펄트 HT+"
  ],
  "护士头饰": [
    "Nurse Headband",
    "간호사 머리띠"
  ],
  "护士宝宝": [
    "Nurse Bazzi",
    "간호사배찌"
  ],
  "护士车牌": [
    "Nurse License Plate",
    "간호사 번호판"
  ],
  "护目镜幸运卡": [
    "Goggles Lucky Card",
    "고글럭키카드"
  ],
  "拉克兰小屋背景": [
    "Lachlan Room Background",
    "Lachlan 마이룸 배경"
  ],
  "拉萨宝石": [
    "Lhasa Gem",
    "라사 보석"
  ],
  "拉诺产鲑鱼": [
    "Lano Salmon",
    "라노 연어"
  ],
  "招牌炸鸡气球": [
    "Signature Fried Chicken Balloon",
    "시그니처 프라이드치킨 풍선"
  ],
  "招财猫头饰": [
    "Lucky Cat Headband",
    "복고양이 머리띠"
  ],
  "拼图护目镜": [
    "Puzzle Goggles",
    "퍼즐 고글"
  ],
  "指南针头饰": [
    "Compass Headband",
    "나침반 머리띠"
  ],
  "挑战头饰": [
    "Challenge Headband",
    "도전 머리띠"
  ],
  "挑战气球": [
    "Challenge Balloon",
    "도전 풍선"
  ],
  "挑战者卡片": [
    "Challenger Card",
    "챌린저 카드"
  ],
  "挖掘机 HT": [
    "Excavator HT",
    "굴삭기 HT"
  ],
  "捍卫者PRO": [
    "Defender PRO",
    "디펜더 PRO"
  ],
  "捍卫者PRO黄金版": [
    "Defender PRO Gold Edition",
    "Defender PRO 골드 에디션"
  ],
  "捍卫者SR": [
    "Defender SR",
    "디펜더 SR"
  ],
  "捍卫者升级箱": [
    "Defender Upgrade Box",
    "디펜더 업그레이드 상자"
  ],
  "换人手杖": [
    "Substitute Cane",
    "선수 교체 지팡이"
  ],
  "捧花气球": [
    "Bouquet Balloon",
    "꽃다발 풍선"
  ],
  "掠夺者虎啸 V1": [
    "Predator Tiger Roar V1",
    "프레데터 타이거 로어 V1"
  ],
  "掠夺者虎啸 V1卡片": [
    "Predator Tiger Roar V1 Card",
    "Predator Tiger Roar V1 카드"
  ],
  "探长": [
    "Inspector",
    "검사관"
  ],
  "探长 더미": [
    "Inspector Dummy",
    "경감 더미"
  ],
  "探长头饰": [
    "Inspector Headband",
    "경감 머리띠"
  ],
  "探长小乖": [
    "Inspector Uni",
    "우니 경위"
  ],
  "探长气球": [
    "Inspector Balloon",
    "경위 풍선"
  ],
  "探险家指南针头饰": [
    "Explorer Compass Headband",
    "Explorer Compass 머리띠"
  ],
  "探险家指南针气球": [
    "Explorer Compass Balloon",
    "탐험가 나침반 풍선"
  ],
  "探险币": [
    "Adventure Coin",
    "모험 코인"
  ],
  "探险队勋章": [
    "Expedition Medal",
    "원정 메달"
  ],
  "探险队印迹": [
    "Expedition Skid Mark",
    "Expedition Team스키드 마크"
  ],
  "探险队护目镜": [
    "Expedition Goggles",
    "원정대 고글"
  ],
  "探险队照明灯手杖": [
    "Expedition Light Cane",
    "탐험대 조명등 지팡이"
  ],
  "探险队背包气球": [
    "Expedition Backpack Balloon",
    "원정대 배낭 풍선"
  ],
  "探险队补给箱": [
    "Expedition Supply Box",
    "원정 보급품 상자"
  ],
  "推土机 HT": [
    "Dozer HT",
    "도저 HT"
  ],
  "推土机HT无限券": [
    "Bulldozer HT Unlimited Coupon",
    "불도저 HT 무제한 쿠폰"
  ],
  "搞笑护目镜": [
    "Funny Goggles",
    "웃긴 고글"
  ],
  "摇摇木马 迅": [
    "Rocking Horse XUN",
    "흔들목마 XUN"
  ],
  "摩天轮头饰": [
    "Ferris Wheel Headband",
    "대관람차 머리띠"
  ],
  "摩天轮手杖": [
    "Ferris Wheel Cane",
    "대관람차 지팡이"
  ],
  "摩托护目镜": [
    "Motorcycle Goggles",
    "오토바이 고글"
  ],
  "摩托艇 Z7+": [
    "Motorboat Z7+",
    "모터보트 Z7+"
  ],
  "摩托车护目镜": [
    "Motorcycle Goggles",
    "오토바이 고글"
  ],
  "摩羯座胖墩": [
    "Capricorn Kephi",
    "염소자리케피"
  ],
  "摩羯座胖墩气球": [
    "Capricorn Kephi Balloon",
    "염소자리케피 풍선"
  ],
  "擂台赛气球": [
    "Arena Challenge Balloon",
    "도전 경기 풍선"
  ],
  "擎天柱": [
    "Optimus Prime",
    "옵티머스 프라임"
  ],
  "擎天柱头饰": [
    "Optimus Prime Headband",
    "Optimus Prime 머리띠"
  ],
  "擎天柱手杖": [
    "Optimus Prime Cane",
    "옵티머스 프라임 지팡이"
  ],
  "擎天柱气球": [
    "Optimus Prime Balloon",
    "옵티머스 프라임 풍선"
  ],
  "擎小柱": [
    "Qing Xiaozhu",
    "칭 샤오주"
  ],
  "擦汗巾头饰": [
    "Sweat Towel Headband",
    "땀수건 머리띠"
  ],
  "改装保护锁": [
    "Modification protection lock",
    "수정 방지 잠금 장치"
  ],
  "改装箱": [
    "Modification box",
    "수정 상자"
  ],
  "改装部件幸运卡": [
    "Modified Parts Lucky Card",
    "개조된 부품 행운의 카드"
  ],
  "改装魔方": [
    "Modified Rubik’s Cube",
    "수정된 루빅스 큐브"
  ],
  "改装魔方结晶": [
    "Modified Rubik’s Cube Crystal",
    "수정된 루빅스 큐브 크리스탈"
  ],
  "攻击力+1卡片": [
    "Attack +1 card",
    "공격력 +1 카드"
  ],
  "攻击力+2卡片": [
    "Attack +2 card",
    "공격력 +2 카드"
  ],
  "攻击力+3卡片": [
    "Attack +3 card",
    "공격력 +3 카드"
  ],
  "攻击力+4卡片": [
    "Attack +4 card",
    "공격력 +4 카드"
  ],
  "放大镜手杖": [
    "Magnifying glass Cane",
    "돋보기 지팡이"
  ],
  "放映机 PRO": [
    "Projector PRO",
    "프로젝터 PRO"
  ],
  "故事第三章头饰": [
    "Story Chapter 3 Headband",
    "이야기 3장 머리띠"
  ],
  "故事第三章手杖": [
    "Story Chapter 3 Cane",
    "스토리 3장 지팡이"
  ],
  "故事第三章护目镜": [
    "Story Chapter 3 Goggles",
    "스토리 3장 고글"
  ],
  "故事第三章气球": [
    "Story Chapter 3 Balloon",
    "스토리 3장 풍선"
  ],
  "敏捷型方向盘": [
    "Agility Steering Wheel",
    "민첩성 스티어링 휠"
  ],
  "救世 9": [
    "Salvation 9",
    "구원 9"
  ],
  "救世 迅": [
    "Salvation XUN",
    "구원 XUN"
  ],
  "救护车": [
    "Ambulance",
    "구급차"
  ],
  "救护车头饰": [
    "Ambulance Headband",
    "구급차 머리띠"
  ],
  "救护车气球": [
    "Ambulance Balloon",
    "구급차 풍선"
  ],
  "救护车灯头饰": [
    "Ambulance Light Headband",
    "구급차 경광등 머리띠"
  ],
  "救护车茜茜": [
    "Ambulance Cici",
    "구급차시시"
  ],
  "救援马甲气球": [
    "Rescue Vest Balloon",
    "구조조끼 풍선"
  ],
  "教师节气球": [
    "Teacher’s Day Balloon",
    "스승의 날 풍선"
  ],
  "敞篷老爷车": [
    "Convertible Classic Car",
    "컨버터블 클래식카"
  ],
  "敞篷老爷车 9": [
    "Convertible Classic Car 9",
    "컨버터블 클래식카 9"
  ],
  "敞篷老爷车 R": [
    "Convertible Classic Car R",
    "컨버터블 클래식카 R"
  ],
  "敞篷老爷车喷漆": [
    "Convertible Classic Car Paint",
    "컨버터블 클래식 자동차 페인트"
  ],
  "敞篷老爷车染色剂": [
    "Convertible Classic Car Dye",
    "오픈 클래식카 염색약"
  ],
  "敞篷老爷车气球": [
    "Convertible Classic Car Balloon",
    "컨버터블 클래식 자동차 풍선"
  ],
  "敞篷跑车 V1": [
    "Roadster V1",
    "로드스터 V1"
  ],
  "敞篷轿 X": [
    "Convertible Car X",
    "컨버터블 자동차 X"
  ],
  "数字变更券": [
    "Digital Change Coupon",
    "디지털 변경 쿠폰"
  ],
  "数星星的夜晚": [
    "A night of counting stars",
    "별 헤는 밤"
  ],
  "数码相机气球": [
    "Digital Camera Balloon",
    "디지털카메라 풍선"
  ],
  "敲鼓猫": [
    "Drum Cat",
    "드럼캣"
  ],
  "敲鼓猫宝石": [
    "Drum Cat Gem",
    "드럼 캣 젬"
  ],
  "整蛊盒子气球": [
    "Tricky Box Balloon",
    "Tricky Box 풍선"
  ],
  "斑点狗气球": [
    "Dalmatian Balloon",
    "달마시안 풍선"
  ],
  "斑马SR": [
    "Zebra SR",
    "제브라 SR"
  ],
  "料理师勺手杖": [
    "Cooker’s Spoon Cane",
    "밥솥수저 지팡이"
  ],
  "斧头手杖": [
    "Ax Cane",
    "Axe 지팡이"
  ],
  "新/回归玩家欢迎箱": [
    "New/Returning Player Welcome Box",
    "신규/복귀 플레이어 환영 상자"
  ],
  "新书包气球": [
    "New school bag Balloon",
    "새 책가방 풍선"
  ],
  "新学期书包": [
    "New semester schoolbag",
    "새학기 책가방"
  ],
  "新学期卡丁车宝石": [
    "New Semester Kart Gem",
    "새학기카트 보석"
  ],
  "新学期打折券": [
    "New semester discount coupon",
    "새학기 할인쿠폰"
  ],
  "新学期礼盒": [
    "New Semester Gift Box",
    "새학기 선물상자"
  ],
  "新宝石": [
    "New Gem",
    "새로운 보석"
  ],
  "新宠物幸运卡": [
    "New pet lucky card",
    "새로운 애완동물 행운 카드"
  ],
  "新年快乐炫光": [
    "Happy New Year Aura",
    "새해 복 많이 받으세요 오라"
  ],
  "新年装熊猫": [
    "New Year costume panda",
    "새해 의상 팬더"
  ],
  "新手折扣券": [
    "Newbie discount coupon",
    "새내기 할인쿠폰"
  ],
  "新春礼盒": [
    "New Year Gift Box",
    "새해 선물 상자"
  ],
  "新玩家福利活动券": [
    "New player welfare event coupon",
    "신규선수 복지 이벤트 쿠폰"
  ],
  "新疆888车牌": [
    "Xinjiang 888 license plate",
    "신장 888 번호판"
  ],
  "新稀有车辆礼盒": [
    "New Rare Vehicle Gift Box",
    "새로운 희귀 차량 선물 상자"
  ],
  "新角色幸运卡": [
    "New Character Lucky Card",
    "신규 캐릭터 행운카드"
  ],
  "方程式 Z7": [
    "Formula Z7",
    "포뮬러 Z7"
  ],
  "方程式PRO特别款": [
    "Formula PRO Special Edition",
    "Formula PRO 스페셜 에디션"
  ],
  "方程式SR-Z": [
    "Formula SR-Z",
    "포뮬러 SR-Z"
  ],
  "方程式护目镜": [
    "Equation Goggles",
    "Equation 고글"
  ],
  "方程式纪念气球": [
    "Formula Memorial Balloon",
    "포뮬러 기념 풍선"
  ],
  "方程式纪念车牌": [
    "Formula Commemorative License Plate",
    "포뮬러 기념 번호판"
  ],
  "方程式赛车PRO": [
    "Formula Racing PRO",
    "포뮬러 레이싱 PRO"
  ],
  "方程式赛车SR–T": [
    "Formula Racing SR–T",
    "포뮬러 레이싱 SR–T"
  ],
  "旗袍卡洛儿": [
    "Cheongsam Carol",
    "청삼캐롤"
  ],
  "旗袍卡洛儿宝石": [
    "Cheongsam Carol Gem",
    "청삼캐롤 보석"
  ],
  "旗袍奈尔": [
    "Cheongsam Nair",
    "청삼나이르"
  ],
  "旗袍月熙": [
    "Cheongsam Wolhui",
    "청삼월희"
  ],
  "无名": [
    "Unnamed",
    "이름 없음"
  ],
  "无名护目镜": [
    "Nameless Goggles",
    "무명 고글"
  ],
  "无名气球": [
    "Nameless Balloon",
    "무명 풍선"
  ],
  "无名炫光": [
    "Nameless Aura",
    "무명 오라"
  ],
  "无情金属人": [
    "Heartless Metal Man",
    "무정한 금속 인간"
  ],
  "无敌马桶车 R4": [
    "Invincible toilet cart R4",
    "무적의 변기카트 R4"
  ],
  "无敌马桶车PRO": [
    "Invincible Toilet Cart PRO",
    "무적 화장실 카트 PRO"
  ],
  "无线电手杖": [
    "Radio Cane",
    "라디오 지팡이"
  ],
  "无限制V1 车辆盒": [
    "Unlimited V1 Vehicle Box",
    "무제한 V1 차량 상자"
  ],
  "无限制宠物齿轮": [
    "Unlimited Pet Gear",
    "펫 기어 무제한"
  ],
  "无限制小屋背景齿轮": [
    "Unlimited Room Background Gear",
    "Unlimited마이룸 배경기어"
  ],
  "无限制装饰道具齿轮": [
    "Unlimited Decoration Props Gear",
    "무제한 장식 소품 기어"
  ],
  "无限制角色齿轮": [
    "Unlimited Character Gear",
    "무제한 캐릭터 기어"
  ],
  "无限制车辆购买劵": [
    "Unlimited vehicle purchase coupon",
    "차량 무제한 구매 쿠폰"
  ],
  "无限制飞行宠物齿轮": [
    "Unlimited Flying Pet Gear",
    "무제한 비행 애완동물 기어"
  ],
  "日影": [
    "Ilyeong",
    "일영"
  ],
  "日影 더미": [
    "Ilyeong Dummy",
    "일영 더미"
  ],
  "日影宝石": [
    "Ilyeong Gem",
    "일영 보석"
  ],
  "日影气球": [
    "Ilyeong Balloon",
    "일영 풍선"
  ],
  "早餐包气球": [
    "Breakfast Bag Balloon",
    "아침빵 풍선"
  ],
  "时空飞船头饰": [
    "Spaceship Headband",
    "시공 우주선 머리띠"
  ],
  "时间沙漏": [
    "Time Hourglass",
    "시간 모래시계"
  ],
  "时间沙漏气球": [
    "Time Hourglass Balloon",
    "시간의 모래시계 풍선"
  ],
  "时间沙漏箱": [
    "Time Hourglass Box",
    "시간의 모래시계 상자"
  ],
  "时限合成卡": [
    "Time-limited synthesis card",
    "시간 제한 합성 카드"
  ],
  "时髦莫曼": [
    "Fashionable Moman",
    "멋쟁이모만"
  ],
  "时髦黄金莫曼": [
    "Fashionable Gold Moman",
    "패셔너블 골드모만"
  ],
  "明珠港小屋背景": [
    "Pearl Harbor Room Background",
    "진주만 마이룸 배경"
  ],
  "星一龙珠": [
    "Star One Dragon Ball",
    "스타원 드래곤볼"
  ],
  "星七龙珠": [
    "Star Dragon Ball",
    "스타 드래곤볼"
  ],
  "星三龙珠": [
    "Star Three Dragon Balls",
    "스타 3개의 드래곤볼"
  ],
  "星二龙珠": [
    "Star 2 Dragon Ball",
    "스타 2 드래곤볼"
  ],
  "星五龙珠": [
    "Star Five Dragon Balls",
    "스타파이브 드래곤볼"
  ],
  "星六龙珠": [
    "Star Six Dragon Balls",
    "스타 식스 드래곤볼"
  ],
  "星四龙珠": [
    "Star Four Dragon Balls",
    "스타 4 드래곤볼"
  ],
  "星座托帕石头饰": [
    "Constellation Topaz Headband",
    "별자리 토파즈 머리띠"
  ],
  "星座托帕石气球": [
    "Constellation Topaz Balloon",
    "별자리 토파즈 풍선"
  ],
  "星座紫水晶头饰": [
    "Constellation Amethyst Headband",
    "별자리 자수정 머리띠"
  ],
  "星座紫水晶气球": [
    "Constellation Amethyst Balloon",
    "별자리 자수정 풍선"
  ],
  "星座红宝石气球": [
    "Zodiac Ruby Balloon",
    "12궁 루비 풍선"
  ],
  "星座绿宝石头饰": [
    "Constellation Emerald Headband",
    "12궁 에메랄드 머리띠"
  ],
  "星座绿宝石气球": [
    "Constellation Emerald Balloon",
    "12궁 에메랄드 풍선"
  ],
  "星座飞行宠物兑换券": [
    "Constellation Flying Pet Exchange Coupon",
    "별자리 비행펫 교환권"
  ],
  "星星优惠劵": [
    "Star Coupon",
    "스타 쿠폰"
  ],
  "星星头饰": [
    "Star Headband",
    "별 머리띠"
  ],
  "星星宝石": [
    "Star Gem",
    "스타젬"
  ],
  "星星小鸡 HT+": [
    "Star Chick HT+",
    "스타칙 HT+"
  ],
  "星星的炸鸡气球": [
    "Star’s Fried Chicken Balloon",
    "스타의 후라이드치킨 풍선"
  ],
  "星星碰碰宝石": [
    "Stars touch gems",
    "별이 보석을 만진다"
  ],
  "星星碰碰车 Z7+": [
    "Star Bumper Car Z7+",
    "스타 범퍼카 Z7+"
  ],
  "星星锤": [
    "Star Hammer",
    "스타 해머"
  ],
  "星星饰品宝石": [
    "Star jewelry gems",
    "스타 주얼리 보석"
  ],
  "星月手杖": [
    "Xingyue Cane",
    "별월 지팡이"
  ],
  "星月睡衣": [
    "Xingyue Pajamas",
    "Xingyue 잠옷"
  ],
  "星级合金SR": [
    "Star Solid SR",
    "스타솔리드SR"
  ],
  "星蒂气球": [
    "Singdy Balloon",
    "싱디 풍선"
  ],
  "星陨 HT": [
    "Starfall HT",
    "스타폴 HT"
  ],
  "星陨 X": [
    "Starfall X",
    "스타폴X"
  ],
  "星陨之石托帕石": [
    "Falling Stone Topaz",
    "낙석 토파즈"
  ],
  "星陨之石气球": [
    "Star Balloon",
    "별유성석 풍선"
  ],
  "星陨之石紫水晶": [
    "Starfall Stone Amethyst",
    "스타폴 스톤 자수정"
  ],
  "星陨之石红宝石": [
    "Meteorite Ruby",
    "운석 루비"
  ],
  "星陨之石红宝石头饰": [
    "Starfall Stone Ruby Headband",
    "운석 루비 머리띠"
  ],
  "星陨之石绿宝石": [
    "Meteorite Emerald",
    "운석 에메랄드"
  ],
  "星陨之石蓝宝石": [
    "Meteorite Sapphire",
    "운석 사파이어"
  ],
  "星陨之石蓝宝石气球": [
    "Star Sapphire Balloon",
    "스타사파이어 풍선"
  ],
  "星黄礼盒": [
    "Star Yellow Gift Box",
    "별 노란색 선물 상자"
  ],
  "春季齿轮": [
    "Spring Gear",
    "스프링 기어"
  ],
  "春游礼盒": [
    "Spring Outing Gift Box",
    "봄나들이 선물상자"
  ],
  "春节寻宝放大镜": [
    "Spring Festival Treasure Hunt Magnifying Glass",
    "봄 축제 보물 찾기 돋보기"
  ],
  "春节寻宝放大镜气球": [
    "Spring Festival Treasure Hunt Magnifying Glass Balloon",
    "춘제 보물찾기 돋보기 풍선"
  ],
  "春节特别礼物": [
    "Spring Festival special gift",
    "춘절 특별선물"
  ],
  "春节福福袋": [
    "Spring Festival Lucky Bag",
    "춘절 복주머니"
  ],
  "春雷爆竹": [
    "Spring Thunder Firecrackers",
    "봄천둥 폭죽"
  ],
  "晃晃 Z7+": [
    "Huanghuang Z7+",
    "황황 Z7+"
  ],
  "晃晃喷漆": [
    "Danghuang Paint",
    "당황 페인트"
  ],
  "晃晃染色剂": [
    "Shimmering Dye",
    "반짝이는 염색약"
  ],
  "晕晕防尘眼镜": [
    "Halo Dust Glasses",
    "헤일로 더스트 안경"
  ],
  "普天同庆头饰": [
    "Everyone celebrates Headband",
    "모두의 축제 머리띠"
  ],
  "普天同庆手杖": [
    "Everyone celebrates Cane",
    "모두의 축제 지팡이"
  ],
  "普天同庆气球": [
    "Everyone celebrates Balloon",
    "모두가 풍선을 축하합니다"
  ],
  "普通部件 迅": [
    "Common Parts XUN",
    "공용 부품 XUN"
  ],
  "普通锅铲手杖": [
    "Normal Spatula Cane",
    "일반 뒤집개 지팡이"
  ],
  "普通鱼竿": [
    "Normal Fishing Rod",
    "일반낚시대"
  ],
  "普通鲫鱼": [
    "Common crucian carp",
    "일반붕어"
  ],
  "晾衣架头饰": [
    "Clothes Drying Rack Headband",
    "빨래 건조대 머리띠"
  ],
  "暑假休闲气球": [
    "Summer Vacation Leisure Balloon",
    "여름방학 레저 풍선"
  ],
  "暖春小屋背景": [
    "Warm Spring Room Background",
    "따뜻한 봄 마이룸 배경"
  ],
  "暗夜头饰": [
    "Dark Night Headband",
    "Dark Night 머리띠"
  ],
  "暗夜骑士": [
    "Dark Night Knight",
    "다크나이트기사"
  ],
  "暗影宙斯": [
    "Shadow Zeus",
    "그림자 제우스"
  ],
  "暗影棘冠头饰": [
    "Shadow Crown Headband",
    "그림자의 왕관 머리띠"
  ],
  "暗影骷髅 9": [
    "Shadow Skull 9",
    "그림자 해골 9"
  ],
  "暗银色喷漆": [
    "Dark Silver Paint",
    "다크 실버 페인트"
  ],
  "暗银色染色剂": [
    "Dark Silver Dye",
    "다크실버 염색약"
  ],
  "暗黑之光护目镜": [
    "Dark Light Goggles",
    "다크라이트 고글"
  ],
  "暗黑之眼头饰": [
    "Dark Eyes Headband",
    "Dark Eyes 머리띠"
  ],
  "暗黑威龙 迅": [
    "Dark Dragon XUN",
    "암흑룡 XUN"
  ],
  "暗黑宝宝": [
    "Dark Bazzi",
    "다크배찌"
  ],
  "暗黑宝宝宠物": [
    "Dark Bazzi Pet",
    "다크 배찌 펫"
  ],
  "暗黑影子气球": [
    "Dark Shadow Balloon",
    "다크섀도 풍선"
  ],
  "暗黑影镰手杖": [
    "Dark Shadow Sickle Cane",
    "Dark Shadow Sickle 지팡이"
  ],
  "暗黑炫光": [
    "Dark Aura",
    "다크 오라"
  ],
  "暴走克丽丝": [
    "Running Chrissy",
    "달리는 크리시"
  ],
  "暴走敞篷跑车 迅": [
    "Rogue Roadster XUN",
    "도적 로드스터 XUN"
  ],
  "暴走敞篷跑车气球": [
    "Balloon Roadster",
    "로그 로드스터 풍선"
  ],
  "暴走熊猫 HT+": [
    "Rampage Panda HT+",
    "광란 팬더 HT+"
  ],
  "暴走联盟印迹": [
    "Rampage Alliance Skid Mark",
    "Rampage Alliance스키드 마크"
  ],
  "暴走联盟气球": [
    "Rampage Alliance Balloon",
    "폭주 연합 풍선"
  ],
  "暴走飓风Z7+": [
    "Rampage Hurricane Z7+",
    "램페이지 허리케인 Z7+"
  ],
  "暴走飓风Z7+引擎": [
    "Rampage Hurricane Z7+ Engine",
    "Rampage Hurricane Z7+ 엔진"
  ],
  "暴走飓风Z7+无限券": [
    "Rampage Hurricane Z7+ Unlimited Coupon",
    "Rampage Hurricane Z7+ 무제한 쿠폰"
  ],
  "暴走飓风Z7+车体": [
    "Rampage Hurricane Z7+ body",
    "Rampage Hurricane Z7+ 본체"
  ],
  "暴走飓风Z7+车灯": [
    "Rampage Hurricane Z7+ Car Lights",
    "Rampage Hurricane Z7+ 자동차 조명"
  ],
  "暴走飓风Z7+轮胎": [
    "Rampage Hurricane Z7+ Tires",
    "Rampage Hurricane Z7+ 타이어"
  ],
  "暴走黑骑士 HT+": [
    "Rampage Black Knight HT+",
    "램페이지 블랙기사 HT+"
  ],
  "暴躁 北海巨妖": [
    "Grumpy Kraken",
    "심술쟁이 크라켄"
  ],
  "暴雪护目镜": [
    "Blizzard Goggles",
    "블리자드 고글"
  ],
  "暴风雪炫光": [
    "Blizzard Aura",
    "블리자드 오라"
  ],
  "暴龙 9": [
    "Tyrannosaurus 9",
    "티라노사우루스 9"
  ],
  "暴龙 9 더미": [
    "Tyrannosaurus 9 Dummy",
    "티라노사우루스 9 더미"
  ],
  "暴龙 9（网吧）": [
    "Tyrannosaurus 9 (Internet Cafe)",
    "티라노사우루스 9 (인터넷 카페)"
  ],
  "暹罗猫": [
    "Siamese Cat",
    "샴 고양이"
  ],
  "曲奇头饰": [
    "Cookie Headband",
    "쿠키 머리띠"
  ],
  "曲奇气球": [
    "Cookie Balloon",
    "쿠키 풍선"
  ],
  "曲奇碎片": [
    "Cookie Chips",
    "쿠키칩"
  ],
  "更名卡": [
    "Name change card",
    "이름 변경 카드"
  ],
  "曹操": [
    "Cao Cao",
    "조조"
  ],
  "曹操 迅": [
    "Cao Cao XUN",
    "조조순 XUN"
  ],
  "曹操气球": [
    "Cao Cao Balloon",
    "조조 풍선"
  ],
  "曼波公主 9": [
    "Mambo Princess 9",
    "맘보 공주 9"
  ],
  "曼波王子 9": [
    "Mambo Prince 9",
    "맘보 프린스 9"
  ],
  "曼波鱼头饰": [
    "Mambo Headband",
    "개복치 머리띠"
  ],
  "曼波鱼气球": [
    "Mambo Balloon",
    "맘보피쉬 풍선"
  ],
  "曼波鱼王": [
    "Mambo King",
    "맘보 킹"
  ],
  "曼波鱼的哭泣": [
    "The Cry of the Mambo Fish",
    "맘보 물고기의 울음소리"
  ],
  "最强 北海巨妖": [
    "The Strongest North Sea Kraken",
    "북해 최강의 크라켄"
  ],
  "月下门主": [
    "Moon Gate Master",
    "월하문 문주"
  ],
  "月下门的宝物": [
    "The treasure of Yuexiamen",
    "웨샤먼의 보물"
  ],
  "月之国印迹": [
    "Moon Country Skid Mark",
    "The Moon Country스키드 마크"
  ],
  "月之国头饰": [
    "Moon Country Headband",
    "The Kingdom of the Moon 머리띠"
  ],
  "月之国手杖": [
    "Moon Country Cane",
    "달나라 지팡이"
  ],
  "月光主题标志气球": [
    "Moonlight themed logo Balloon",
    "달빛 테마 로고 풍선"
  ],
  "月光之城主题气球": [
    "Moonlight City Theme Balloon",
    "달빛도시 테마 풍선"
  ],
  "月光之城奖牌": [
    "Moonlight Medal",
    "달빛 메달"
  ],
  "月光之城护目镜": [
    "Moonlight Goggles",
    "Moonlight City 고글"
  ],
  "月光头饰": [
    "Moonlight Headband",
    "Moonlight 머리띠"
  ],
  "月光手杖": [
    "Moonlight Cane",
    "달빛 지팡이"
  ],
  "月光护目镜": [
    "Moonlight Goggles",
    "달빛 고글"
  ],
  "月光气球": [
    "Moonlight Balloon",
    "달빛 풍선"
  ],
  "月兔": [
    "Moon Rabbit",
    "달토끼"
  ],
  "月兔 R": [
    "Moon Rabbit R",
    "달토끼R"
  ],
  "月兔 V1": [
    "Moon Rabbit V1",
    "달토끼 V1"
  ],
  "月兔 V1卡片": [
    "Moon Rabbit V1 Card",
    "달토끼 V1 카드"
  ],
  "月兔 X": [
    "Moon Rabbit X",
    "달토끼X"
  ],
  "月兔 迅": [
    "Moon Rabbit XUN",
    "달토끼 XUN"
  ],
  "月兔小屋背景": [
    "Moon Rabbit Room Background",
    "달토끼마이룸 배경"
  ],
  "月兔手杖": [
    "Moon Rabbit Cane",
    "달토끼 지팡이"
  ],
  "月兔气球": [
    "Moon Rabbit Balloon",
    "달토끼 풍선"
  ],
  "月兔飞行宠物": [
    "Moon Rabbit Flying Pet",
    "달토끼 비행 애완동물"
  ],
  "月夜头饰": [
    "Moonlight Headband",
    "달빛밤 머리띠"
  ],
  "月影恶魔贴花": [
    "Moonshadow Demon Decal",
    "문섀도 데몬 데칼"
  ],
  "月影敞篷跑车": [
    "Moonshadow Roadster",
    "문섀도우 로드스터"
  ],
  "月灵": [
    "Yue Ling",
    "웨 링"
  ],
  "月熙": [
    "Wolhui",
    "월희"
  ],
  "月熙 더미": [
    "Wolhui Dummy",
    "월희 더미"
  ],
  "月熙宝石": [
    "Wolhui Gem",
    "월희 보석"
  ],
  "月熙气球": [
    "Wolhui Balloon",
    "월희 풍선"
  ],
  "月饼": [
    "Mooncake",
    "월병"
  ],
  "月饼套餐A": [
    "Mooncake Set A",
    "월병 세트 A"
  ],
  "月饼套餐B": [
    "Mooncake Set B",
    "월병 세트 B"
  ],
  "月饼气球": [
    "Mooncake Balloon",
    "월병 풍선"
  ],
  "月饼淡粉红喷漆": [
    "Mooncake Light Pink Paint",
    "월병 라이트 핑크 페인트"
  ],
  "月饼淡粉红染色剂": [
    "Mooncake Light Pink Dye",
    "월병 연분홍 염색약"
  ],
  "月饼礼盒": [
    "Mooncake Gift Box",
    "월병 선물 상자"
  ],
  "月饼车牌": [
    "Mooncake license plate",
    "월병 번호판"
  ],
  "月饼配送车 9": [
    "Mooncake delivery truck 9",
    "월병 배달트럭 9"
  ],
  "有机草莓酱气球": [
    "Organic Strawberry Jam Balloon",
    "유기농 딸기잼 풍선"
  ],
  "有营养的鳗鱼": [
    "Nutritious eel",
    "영양가득한 장어"
  ],
  "有钱人气球": [
    "Rich Man Balloon",
    "부자 풍선"
  ],
  "有钱人炫光": [
    "Rich Man Aura",
    "리치맨 오라"
  ],
  "期限制宠物齿轮": [
    "Issue Limited Pet Gear",
    "한정 펫 기어 발행"
  ],
  "期限制装饰道具齿轮": [
    "Limited period decorative prop gear",
    "기간 한정 장식 소품 기어"
  ],
  "期限制角色齿轮": [
    "Limited character gear",
    "한정 캐릭터 기어"
  ],
  "期限制车手栏背景自选券": [
    "Limited Rider Slot Background Voucher",
    "기간한정폭폭 배경선택쿠폰"
  ],
  "期限制飞行宠物齿轮": [
    "Limited Flying Pet Gear",
    "제한된 비행 애완동물 기어"
  ],
  "木兰": [
    "Mulan",
    "뮬란"
  ],
  "木兰气球": [
    "Mulan Balloon",
    "뮬란 풍선"
  ],
  "木剑手杖": [
    "Wooden Sword Cane",
    "목검 지팡이"
  ],
  "木臼": [
    "Wooden mortar",
    "나무절구"
  ],
  "木臼棒": [
    "Wooden Mortar Stick",
    "나무 모르타르 막대"
  ],
  "木马头饰": [
    "Trojan Headband",
    "목마 머리띠"
  ],
  "朱黄色喷漆": [
    "Vermilion Yellow Paint",
    "버밀리온 페인트"
  ],
  "朱黄色染色剂": [
    "Crimson Dye",
    "주황색 염색약"
  ],
  "朵朵 Z7+": [
    "Duoduo Z7+",
    "듀오듀오 Z7+"
  ],
  "机器人头部": [
    "Robot Head",
    "로봇 헤드"
  ],
  "机器人护目镜": [
    "Robot Goggles",
    "로봇 고글"
  ],
  "机器人气球": [
    "Robot Balloon",
    "로봇 풍선"
  ],
  "机器人胳膊": [
    "Robotic Arm",
    "로봇 팔"
  ],
  "机器人腿部": [
    "Robotic Legs",
    "로봇 다리"
  ],
  "机器人蓝蓝": [
    "Robot Marid",
    "로봇마리드"
  ],
  "机器人身体": [
    "Robot Body",
    "로봇 본체"
  ],
  "机器宝宝": [
    "Machine Bazzi",
    "머신배찌"
  ],
  "机器宝宝斗士": [
    "Robot Bazzi Fighter",
    "머신배찌파이터"
  ],
  "机器皮蛋": [
    "Machine Dao",
    "머신다오"
  ],
  "机器皮蛋斗士": [
    "Robot Dao Fighter",
    "머신다오파이터"
  ],
  "机枪手杖": [
    "Machine Gun Cane",
    "머신건 지팡이"
  ],
  "机械小强": [
    "Mechanical Mos",
    "메커니컬 모스"
  ],
  "机械气球": [
    "Mechanical Balloon",
    "기계식 풍선"
  ],
  "机械熊猫宝宝": [
    "Mechanical Panda Cub",
    "기계 아기 판다"
  ],
  "机械熊猫气球": [
    "Mechanical Panda Balloon",
    "기계 팬더 풍선"
  ],
  "机械熊猫车PRO": [
    "Mechanical Panda Car PRO",
    "기계 팬더 자동차 PRO"
  ],
  "机械皮蛋": [
    "Mechanical Dao",
    "기계다오"
  ],
  "机械神秘工头": [
    "Mechanical Mysterious Foreman",
    "Mechanical수수께끼의 반장"
  ],
  "机械赤龙 V1": [
    "Mechanical Red Dragon V1",
    "기계 레드 드래곤 V1"
  ],
  "机械青龙 V1": [
    "Mechanical Qinglong V1",
    "기계식 Qinglong V1"
  ],
  "机械青龙头饰": [
    "Mechanical Qinglong Headband",
    "기계 청룡 머리띠"
  ],
  "机械青龙气球": [
    "Mechanical Blue Dragon Balloon",
    "기계식 청룡 풍선"
  ],
  "机械鲨鱼 X": [
    "Mechanical Shark X",
    "기계샤크X"
  ],
  "机甲幼龙": [
    "Mecha Dragon",
    "메카 드래곤"
  ],
  "杉雯雯": [
    "Shan Wenwen",
    "산 원원"
  ],
  "杉雯雯气球": [
    "Shan Wenwen Balloon",
    "산 원원 풍선"
  ],
  "村长的礼盒": [
    "Village Chief’s Gift Box",
    "촌장의 선물 상자"
  ],
  "杜鹃花头饰": [
    "Azalea Headband",
    "진달래 머리띠"
  ],
  "束发茶杯犬": [
    "Tiecup Teacup Dog",
    "타이컵 찻잔개"
  ],
  "杨戬": [
    "Yang Jian",
    "양전"
  ],
  "杨戬气球": [
    "Yang Jian Balloon",
    "양전 풍선"
  ],
  "杯面头饰": [
    "Cup Noodles Headband",
    "컵라면 머리띠"
  ],
  "杰克": [
    "Jack",
    "잭"
  ],
  "杰克气球": [
    "Jack Balloon",
    "잭 풍선"
  ],
  "杰克车牌": [
    "Jack License Plate",
    "잭 번호판"
  ],
  "杰森气球": [
    "Jason Balloon",
    "제이슨 풍선"
  ],
  "松鼠气球": [
    "Squirrel Balloon",
    "다람쥐 풍선"
  ],
  "松鼠面具": [
    "Squirrel Mask",
    "다람쥐 가면"
  ],
  "板车Z7宠物": [
    "Cart Z7 Pet",
    "카트 Z7 애완동물"
  ],
  "极冰棉花糖 迅": [
    "Arctic Cotton XUN",
    "극빙 코튼 XUN"
  ],
  "极冰棉花糖 迅气球": [
    "Jibing Cotton XUN Balloon",
    "익스트림 아이스 코튼 XUN 풍선"
  ],
  "极地雪橇车 SE": [
    "Polar Sled SE",
    "폴라 썰매 SE"
  ],
  "极地雪橇车PRO": [
    "Polar Sled Car PRO",
    "폴라 썰매카 PRO"
  ],
  "极影敞篷跑车 迅": [
    "Jiying Cabriolet XUN",
    "지잉 카브리올레 XUN"
  ],
  "极影敞篷跑车气球": [
    "Jiying Cabriolet Balloon",
    "지잉 카브리올레 풍선"
  ],
  "极速聚能环": [
    "Extreme speed energy gathering ring",
    "초고속 에너지 수집 링"
  ],
  "极限宝石": [
    "Extreme Gem",
    "극강의 보석"
  ],
  "果树": [
    "Fruit Tree",
    "과일나무"
  ],
  "果树3阶段": [
    "Fruit Tree Stage 3",
    "과일나무 3단계"
  ],
  "枫叶印迹": [
    "Maple Leaf Skid Mark",
    "Maple Leaf스키드 마크"
  ],
  "枫叶头饰": [
    "Maple Leaf Headband",
    "단풍잎 머리띠"
  ],
  "枫叶手杖": [
    "Maple Leaf Cane",
    "Maple Leaf 지팡이"
  ],
  "枫叶欢迎箱": [
    "Maple Leaf Welcome Box",
    "단풍잎 환영 상자"
  ],
  "枫叶气球": [
    "Maple Leaf Balloon",
    "단풍잎 풍선"
  ],
  "枫叶炫光": [
    "Maple Leaf Aura",
    "단풍잎 오라"
  ],
  "枫叶箱": [
    "Maple Leaf Box",
    "단풍잎 상자"
  ],
  "枯竭的纹章": [
    "The Crest of Exhaustion",
    "탈진의 문장"
  ],
  "染色剂兑换券": [
    "Dye Voucher",
    "염색약교환권"
  ],
  "柠檬头饰": [
    "Lemon Headband",
    "레몬 머리띠"
  ],
  "柠檬棒棒糖": [
    "Lemon Lollipop",
    "레몬 롤리팝"
  ],
  "柠檬汽水气球": [
    "Lemonade Balloon",
    "레모네이드 풍선"
  ],
  "查尔斯": [
    "Charles",
    "찰스"
  ],
  "查尔斯的幸运宝石": [
    "Charles’ Lucky Gem",
    "찰스의 행운의 보석"
  ],
  "查尔斯的幸运宝石气球": [
    "Charles’ Lucky Gem Balloon",
    "찰스의 행운의 보석 풍선"
  ],
  "查尔斯的秘密宝箱": [
    "Charles’ Secret Chest",
    "찰스의 비밀 상자"
  ],
  "查尔斯的金戒指": [
    "Charles’ gold ring",
    "찰스의 금반지"
  ],
  "查理气球": [
    "Charlie Balloon",
    "찰리 풍선"
  ],
  "查理的头饰": [
    "Charlie’s Headband",
    "찰리의 머리띠"
  ],
  "查理的奶酪手杖": [
    "Charlie’s Cheese Cane",
    "찰리의 치즈 지팡이"
  ],
  "柳小乖": [
    "Liu Uni",
    "리우우니"
  ],
  "柴犬护目镜": [
    "Shiba Inu Goggles",
    "시바견 고글"
  ],
  "树叶头饰": [
    "Leaves Headband",
    "Leaves 머리띠"
  ],
  "树木": [
    "Trees",
    "나무"
  ],
  "树木宝宝": [
    "Trees Bazzi",
    "나무배찌"
  ],
  "栗子头饰": [
    "Lizi Headband",
    "밤 머리띠"
  ],
  "校服": [
    "School Uniform",
    "교복"
  ],
  "校服气球": [
    "School Uniform Balloon",
    "교복 풍선"
  ],
  "校花黑妞": [
    "School Beauty Dizni",
    "School Beauty디지니"
  ],
  "校车": [
    "School Bus",
    "스쿨버스"
  ],
  "校车 R4": [
    "School Bus R4",
    "스쿨버스 R4"
  ],
  "校车SR": [
    "School Bus SR",
    "스쿨버스 SR"
  ],
  "核桃气球": [
    "Walnut Balloon",
    "호두 풍선"
  ],
  "格子旗印迹": [
    "Checked Flag Skid Mark",
    "체크 플래그 스키드 마크"
  ],
  "格雷": [
    "Gray",
    "그레이"
  ],
  "格雷格": [
    "Greg",
    "그레그"
  ],
  "格雷格气球": [
    "Greg Balloon",
    "그레그 풍선"
  ],
  "格雷气球": [
    "Gray Balloon",
    "그레이 풍선"
  ],
  "桃园结义炫光": [
    "Taoyuan Betrothal Aura",
    "타오위안 결사 오라"
  ],
  "桶装矿泉水气球": [
    "Bottled Mineral Water Balloon",
    "생수병에 담긴 풍선"
  ],
  "梅林": [
    "Merlin",
    "멀린"
  ],
  "梅林气球": [
    "Merlin Balloon",
    "멀린 풍선"
  ],
  "梅花卡片宝石": [
    "Club Card Gem",
    "클럽 카드 보석"
  ],
  "梦之碎片": [
    "Dream Fragment",
    "꿈의 조각"
  ],
  "梦幻SR": [
    "Fantasy SR",
    "판타지SR"
  ],
  "梦幻SR圣诞版": [
    "Fantasy SR Christmas Edition",
    "판타지 SR 크리스마스 에디션"
  ],
  "梳妆镜": [
    "Vanity Mirror",
    "화장거울"
  ],
  "棉棉糖头饰": [
    "Marshmallow Headband",
    "마시멜로 머리띠"
  ],
  "棉棉糖手杖": [
    "Marshmallow Cane",
    "마시멜로 지팡이"
  ],
  "棉棉糖气球": [
    "Marshmallow Balloon",
    "마시멜로 풍선"
  ],
  "棉花糖 9": [
    "Cotton 9",
    "코튼 9"
  ],
  "棉花糖 9 LE": [
    "Cotton 9 LE",
    "코튼 9 LE"
  ],
  "棉花糖 9 XE": [
    "Cotton 9 XE",
    "코튼 9 XE"
  ],
  "棉花糖 C1": [
    "Cotton C1",
    "코튼 C1"
  ],
  "棉花糖 E2": [
    "Cotton E2",
    "코튼 E2"
  ],
  "棉花糖 G3": [
    "Cotton G3",
    "코튼 G3"
  ],
  "棉花糖 HT": [
    "Cotton HT",
    "코튼 HT"
  ],
  "棉花糖 HT LE": [
    "Cotton HT LE",
    "코튼 HT LE"
  ],
  "棉花糖 HT-B": [
    "Cotton HT-B",
    "코튼 HT-B"
  ],
  "棉花糖 HT-H": [
    "Cotton HT-H",
    "코튼 HT-H"
  ],
  "棉花糖 HT-S": [
    "Cotton HT-S",
    "코튼 HT-S"
  ],
  "棉花糖 PRO": [
    "Cotton PRO",
    "코튼 PRO"
  ],
  "棉花糖 PRO-R": [
    "Cotton PRO-R",
    "코튼 PRO-R"
  ],
  "棉花糖 R4": [
    "Cotton R4",
    "코튼 R4"
  ],
  "棉花糖 SR-R": [
    "Cotton SR-R",
    "코튼 SR-R"
  ],
  "棉花糖 SRX V1": [
    "Cotton SRX V1",
    "코튼 SRX V1"
  ],
  "棉花糖 SRX V1卡片": [
    "Cotton SRX V1 Card",
    "코튼 SRX V1 카드"
  ],
  "棉花糖 V1": [
    "Cotton V1",
    "코튼 V1"
  ],
  "棉花糖 V1卡片": [
    "Cotton V1 Card",
    "코튼 V1 카드"
  ],
  "棉花糖 X": [
    "Cotton X",
    "코튼 X"
  ],
  "棉花糖 X XE": [
    "Cotton X XE",
    "코튼 X XE"
  ],
  "棉花糖 X头饰": [
    "Cotton X Headband",
    "코튼 X 머리띠"
  ],
  "棉花糖 X手杖": [
    "Cotton X Cane",
    "코튼 X 지팡이"
  ],
  "棉花糖 X气球": [
    "Cotton X Balloon",
    "코튼 X 풍선"
  ],
  "棉花糖 X炫光": [
    "Cotton X Aura",
    "코튼 X 오라"
  ],
  "棉花糖 Z7圣诞气球": [
    "Cotton Z7 Christmas Balloon",
    "코튼 Z7 크리스마스 풍선"
  ],
  "棉花糖 Z7圣诞版": [
    "Cotton Z7 Christmas Edition",
    "코튼 Z7 크리스마스 에디션"
  ],
  "棉花糖 Z7黄金版": [
    "Cotton Z7 Gold Edition",
    "코튼 Z7 골드 에디션"
  ],
  "棉花糖 迅": [
    "Cotton XUN",
    "코튼 XUN"
  ],
  "棉花糖 迅气球": [
    "Cotton XUN Balloon",
    "코튼 XUN 풍선"
  ],
  "棉花糖9头饰": [
    "Cotton 9 Headband",
    "코튼9 머리띠"
  ],
  "棉花糖9引擎": [
    "Cotton 9 Engine",
    "코튼9엔진"
  ],
  "棉花糖9手杖": [
    "Cotton 9 Cane",
    "코튼9 지팡이"
  ],
  "棉花糖9气球": [
    "Cotton 9 Balloon",
    "코튼9 풍선"
  ],
  "棉花糖9车体": [
    "Cotton 9 Body",
    "코튼9 본체"
  ],
  "棉花糖9车灯": [
    "Cotton 9 car light",
    "코튼9 자동차 조명"
  ],
  "棉花糖9轮胎": [
    "Cotton 9 Tires",
    "코튼9 타이어"
  ],
  "棉花糖HT9折券": [
    "Cotton HT 10% discount coupon",
    "코튼HT 10% 할인쿠폰"
  ],
  "棉花糖HT升级部件": [
    "Cotton HT upgrade parts",
    "코튼HT 업그레이드 부품"
  ],
  "棉花糖PRO极限版": [
    "Cotton PRO Extreme Edition",
    "코튼PRO 익스트림 에디션"
  ],
  "棉花糖PRO限定版": [
    "Cotton PRO Limited Edition",
    "코튼PRO 한정판"
  ],
  "棉花糖SR": [
    "Cotton SR",
    "코튼SR"
  ],
  "棉花糖SRX-9": [
    "Cotton SRX-9",
    "코튼SRX-9"
  ],
  "棉花糖SR无限券": [
    "Cotton SR unlimited coupons",
    "코튼SR 무제한 쿠폰"
  ],
  "棉花糖SR极光版": [
    "Cotton SR Aurora Edition",
    "코튼SR 오로라 에디션"
  ],
  "棉花糖SR烈焰版": [
    "Cotton SR Flame Edition",
    "코튼SR 불꽃 에디션"
  ],
  "棉花糖SR绝影版": [
    "Cotton SR Ultimate Edition",
    "코튼SR 얼티밋 에디션"
  ],
  "棉花糖SR至尊版": [
    "Cotton SR Extreme Edition",
    "코튼SR 슈프림 에디션"
  ],
  "棉花糖Z7": [
    "Cotton Z7",
    "코튼Z7"
  ],
  "棉花糖Z7-E": [
    "Cotton Z7-E",
    "코튼Z7-E"
  ],
  "棉花糖Z7-STAR": [
    "Cotton Z7-STAR",
    "코튼Z7-STAR"
  ],
  "棉花糖Z7引擎部件": [
    "Cotton Z7 Engine Parts",
    "코튼Z7 엔진 부품"
  ],
  "棉花糖Z7无限券": [
    "Cotton Z7 unlimited coupons",
    "코튼Z7 무제한 쿠폰"
  ],
  "棉花糖Z7纪念气球": [
    "Cotton Z7 Memorial Balloon",
    "코튼Z7 기념 풍선"
  ],
  "棉花糖Z7车牌": [
    "Cotton Z7 license plate",
    "코튼Z7 번호판"
  ],
  "棉花糖手杖": [
    "Cotton Cane",
    "코튼 지팡이"
  ],
  "棉花糖时间胶囊": [
    "Cotton Time Capsule",
    "코튼타임캡슐"
  ],
  "棉花糖气球": [
    "Cotton Balloon",
    "코튼 풍선"
  ],
  "棉花糖泡泡手杖": [
    "Cotton Bubble Cane",
    "코튼버블 지팡이"
  ],
  "棉花糖礼盒": [
    "Cotton Gift Box",
    "코튼선물상자"
  ],
  "棒棒糖头饰": [
    "Lollipop Headband",
    "Lollipop 머리띠"
  ],
  "棒棒糖头饰2": [
    "Lollipop Headband2",
    "Lollipop 머리띠2"
  ],
  "棒球头饰": [
    "Baseball Headband",
    "야구 머리띠"
  ],
  "棒球手皮蛋": [
    "Baseball player Dao",
    "야구선수다오"
  ],
  "棒球气球": [
    "Baseball Balloon",
    "야구 풍선"
  ],
  "森林主题气球": [
    "Forest Theme Balloon",
    "숲 테마 풍선"
  ],
  "森林之王 HT+": [
    "King of the Forest HT+",
    "숲의 왕 HT+"
  ],
  "森林之王-R": [
    "King of the Forest-R",
    "숲의 왕-R"
  ],
  "森林之王手杖": [
    "King of the Forest Cane",
    "숲의 왕 지팡이"
  ],
  "森林奖牌": [
    "Forest Medal",
    "숲의 메달"
  ],
  "森林小屋背景": [
    "Forest Room Background",
    "숲마이룸 배경"
  ],
  "森林皇冠": [
    "Forest Crown",
    "숲의 왕관"
  ],
  "椰子刨冰气球": [
    "Coconut Shaved Ice Balloon",
    "코코넛 빙수 풍선"
  ],
  "椰子树头饰": [
    "Coconut Tree Headband",
    "코코넛나무 머리띠"
  ],
  "椰树手杖": [
    "Coconut Cane",
    "코코넛나무 지팡이"
  ],
  "概念摩托 V1": [
    "Concept Motorcycle V1",
    "콘셉트 오토바이 V1"
  ],
  "概念车 V1": [
    "Concept car V1",
    "콘셉트카 V1"
  ],
  "概念车 V1-L": [
    "Concept car V1-L",
    "콘셉트카 V1-L"
  ],
  "概念车 V1-S": [
    "Concept car V1-S",
    "콘셉트카 V1-S"
  ],
  "概念车 V1气球": [
    "Concept car V1 Balloon",
    "콘셉트카 V1 풍선"
  ],
  "概念车 V1部件碎片": [
    "Concept Car V1 Part Fragment",
    "콘셉트카 V1파츠 조각"
  ],
  "概念车I 迅": [
    "Concept Car I XUN",
    "콘셉트카 I XUN"
  ],
  "概念车S 迅-B": [
    "Concept car S XUN-B",
    "컨셉카 S XUN-B"
  ],
  "概念车S 迅-L": [
    "Concept car S XUN-L",
    "컨셉카 S XUN-L"
  ],
  "概念车S 迅-S": [
    "Concept car S XUN-S",
    "컨셉카 S XUN-S"
  ],
  "概念车SR": [
    "Concept car SR",
    "콘셉트카 SR"
  ],
  "概念车SRX": [
    "Concept car SRX",
    "컨셉카 SRX"
  ],
  "概念车X-A": [
    "Concept Car X-A",
    "콘셉트카 X-A"
  ],
  "概念车X-A体验版": [
    "Concept car X-A trial version",
    "컨셉카 X-A 체험판"
  ],
  "概念车X-M": [
    "Concept car X-M",
    "컨셉카 X-M"
  ],
  "概念车X宝石": [
    "Concept Kart X Gem",
    "콘셉트 카트 X 보석"
  ],
  "模范生气球": [
    "Model Student Balloon",
    "모범학생 풍선"
  ],
  "樱花头饰": [
    "Sakura Headband",
    "사쿠라 머리띠"
  ],
  "樱花护目镜": [
    "Sakura Goggles",
    "사쿠라 고글"
  ],
  "樱花炫光": [
    "Sakura Aura",
    "사쿠라 오라"
  ],
  "樱花狐狸": [
    "Sakura Fox",
    "사쿠라 여우"
  ],
  "橄榄油宝石": [
    "Olive Oil Gem",
    "올리브 오일 보석"
  ],
  "橄榄球气球": [
    "Rugby Balloon",
    "럭비 풍선"
  ],
  "橘黄色车手名喷漆": [
    "Orange rider name Paint",
    "오렌지 라이더 이름 페인트"
  ],
  "橙子头饰": [
    "Orange Headband",
    "오렌지 머리띠"
  ],
  "橙石": [
    "Orange Stone",
    "오렌지스톤"
  ],
  "橙色“卡”宝石": [
    "Orange “Card” Gem",
    "주황색 “카드” 보석"
  ],
  "橙色幸运手套": [
    "Orange Lucky Gloves",
    "주황색 행운의 장갑"
  ],
  "橙色水气球": [
    "Orange Water Balloon",
    "오렌지워터 풍선"
  ],
  "橙色神秘撞木": [
    "Orange Mysterious Wood Hit",
    "오렌지 신비한 나무 히트"
  ],
  "橙色神钟": [
    "Orange Divine Bell",
    "오렌지 디바인 벨"
  ],
  "橙色福袋": [
    "Orange Lucky Bag",
    "주황색 복주머니"
  ],
  "橙色龙珠": [
    "Orange Dragon Ball",
    "오렌지 드래곤볼"
  ],
  "橙黄箱": [
    "Orange box",
    "주황색 상자"
  ],
  "橡子果": [
    "Acorn Fruit",
    "도토리 열매"
  ],
  "橡子果护目镜": [
    "Acorn Goggles",
    "도토리열매 고글"
  ],
  "橡子果炫光": [
    "Acorn Fruit Aura",
    "도토리 열매 오라"
  ],
  "橡树果头饰": [
    "Acorn Headband",
    "도토리 머리띠"
  ],
  "橡树果气球": [
    "Acorn Balloon",
    "도토리 풍선"
  ],
  "橡皮擦头饰": [
    "Eraser Headband",
    "지우개 머리띠"
  ],
  "欢乐聚享装": [
    "Happy gathering outfit",
    "행복한 모임 의상"
  ],
  "欢乐行GP车牌": [
    "Happy Line GP License Plate",
    "해피라인 GP 번호판"
  ],
  "欢庆爆竹": [
    "Celebrating Firecrackers",
    "폭죽 축하"
  ],
  "欢度国庆气球": [
    "Celebrating the National Day Balloon",
    "국경일 축하 풍선"
  ],
  "欢欢头饰": [
    "Huanhuan Headband",
    "Huanhuan 머리띠"
  ],
  "欢迎燃烧礼盒": [
    "Welcome Burning Gift Box",
    "웰컴 불타는 선물 상자"
  ],
  "欢迎箱": [
    "Welcome Box",
    "웰컴박스"
  ],
  "歌剧面具": [
    "Opera Mask",
    "오페라 마스크"
  ],
  "正义 9": [
    "Justice 9",
    "저스티스 9"
  ],
  "正义 HT XE": [
    "Justice HT XE",
    "저스티스 HT XE"
  ],
  "正义 HT+": [
    "Justice HT+",
    "저스티스 HT+"
  ],
  "正义 V1": [
    "Justice V1",
    "저스티스 V1"
  ],
  "正义 X": [
    "Justice X",
    "저스티스X"
  ],
  "正义 Z7": [
    "Justice Z7",
    "저스티스 Z7"
  ],
  "正义SR": [
    "Justice SR",
    "저스티스 SR"
  ],
  "正义SR破风尾翼": [
    "Justice SR broken wind rear wing",
    "저스티스 SR 브로큰 윈드 리어 윙"
  ],
  "正义SR－W型": [
    "Justice SR-W type",
    "저스티스 SR-W형"
  ],
  "正义警犬": [
    "Justice Police Dog",
    "법무경찰견"
  ],
  "武士": [
    "Samurai",
    "사무라이"
  ],
  "武术熊猫": [
    "Martial Arts Panda",
    "무술 팬더"
  ],
  "武术熊猫手杖": [
    "Martial Arts Panda Cane",
    "무술 판다 지팡이"
  ],
  "武术熊猫气球": [
    "Martial Arts Panda Balloon",
    "무술판다 풍선"
  ],
  "死神 9": [
    "Death 9",
    "죽음 9"
  ],
  "残破玩偶宝宝 迅": [
    "Broken Doll Bazzi XUN",
    "깨진 인형배찌 XUN"
  ],
  "残破玩偶气球": [
    "Broken Doll Balloon",
    "깨진 인형 풍선"
  ],
  "残破玩偶皮蛋 迅": [
    "Broken Doll Dao XUN",
    "깨진 인형다오 XUN"
  ],
  "残破玩偶箱": [
    "Broken Doll Box",
    "깨진 인형 상자"
  ],
  "残破玩偶黑妞 迅": [
    "Broken Doll Dizni XUN",
    "깨진 인형디지니 XUN"
  ],
  "残破的石板（右）": [
    "Broken stone slab (right)",
    "깨진 석판(오른쪽)"
  ],
  "残破的石板（左）": [
    "Broken stone slab (left)",
    "깨진 석판(왼쪽)"
  ],
  "母亲节快乐气球": [
    "Happy Mother’s Day Balloon",
    "어버이날 축하해요 풍선"
  ],
  "毒刺 9": [
    "Stinger 9",
    "스팅어 9"
  ],
  "毒刺 9 XE": [
    "Stinger 9 XE",
    "스팅어 9 XE"
  ],
  "毒刺 V1": [
    "Stinger V1",
    "스팅어 V1"
  ],
  "毒刺 X": [
    "Stinger X",
    "스팅어X"
  ],
  "毒刺 X卡片": [
    "Stinger X Card",
    "스팅어 X 카드"
  ],
  "毒刺 Z7": [
    "Stinger Z7",
    "스팅어 Z7"
  ],
  "毒刺Z7无限券": [
    "Stinger Z7 Unlimited Coupon",
    "스팅어 Z7 무제한 쿠폰"
  ],
  "毒蛇宠物": [
    "Venomous Snake Pet",
    "독사 애완동물"
  ],
  "毒蛇气球": [
    "Venom Balloon",
    "바이퍼 풍선"
  ],
  "毒蛇炫光": [
    "Viper Aura",
    "독사 오라"
  ],
  "比尔手杖": [
    "Bill Cane",
    "빌 지팡이"
  ],
  "比尔气球": [
    "Bill Balloon",
    "빌 풍선"
  ],
  "比尔满月气球": [
    "Bill Full Moon Balloon",
    "빌 만월 풍선"
  ],
  "比尔车牌": [
    "Bill license plate",
    "청구서 번호판"
  ],
  "比拉": [
    "Bila",
    "빌라"
  ],
  "比萨斜塔气球": [
    "Leaning Tower of Pisa Balloon",
    "피사의 사탑 풍선"
  ],
  "毛毛虫 HT+": [
    "Caterpillar HT+",
    "캐터필러 HT+"
  ],
  "毛笔 X": [
    "Written Brush X",
    "붓글씨 X"
  ],
  "气喘呼呼的黑妞": [
    "Dizni panting",
    "헐떡거리는 디지니"
  ],
  "气喘呼呼的黑妞 Toons": [
    "Puffing Dizni Toons",
    "쌕쌕거림 디지니 툰즈"
  ],
  "气喘呼呼的黑妞 X": [
    "Dizni X panting",
    "헐떡이는 디지니 X"
  ],
  "气喘呼呼的黑妞 X test": [
    "Dizni X test out of breath",
    "숨 막히는 디지니 X 테스트"
  ],
  "气息宝石": [
    "Breath Gem",
    "브레스 젬"
  ],
  "气球10000个": [
    "Balloon10000",
    "풍선10000개"
  ],
  "气球幸运卡": [
    "Balloon Lucky Card",
    "풍선럭키카드"
  ],
  "水壶头饰": [
    "Kettle Headband",
    "주전자 머리띠"
  ],
  "水宝石": [
    "Water Gem",
    "워터젬"
  ],
  "水弹手环": [
    "Water bomb bracelet",
    "물폭탄 팔찌"
  ],
  "水弹防水护目镜": [
    "Water Bomb Waterproof Goggles",
    "물폭탄 방수 고글"
  ],
  "水晶礼物盒": [
    "Crystal Gift Box",
    "크리스탈 선물 상자"
  ],
  "水晶螃蟹 9": [
    "Crystal Crab 9",
    "크리스탈 크랩 9"
  ],
  "水晶酷币卡": [
    "Crystal K-Coin Card",
    "Crystal K 코인카드"
  ],
  "水果串串手杖": [
    "Fruit Skewers Cane",
    "과일 꼬치 지팡이"
  ],
  "水果篮 9": [
    "Fruit Basket 9",
    "과일바구니 9"
  ],
  "水枪手杖": [
    "Water Gun Cane",
    "물건 지팡이"
  ],
  "水桶气球": [
    "Bucket Balloon",
    "버킷 풍선"
  ],
  "水滴石": [
    "Dripstone",
    "드립스톤"
  ],
  "水炸弹雪人皮肤卡": [
    "Water bomb snowman skin card",
    "물폭탄 눈사람 스킨카드"
  ],
  "水瓶座气球": [
    "Aquarius Balloon",
    "물병자리 풍선"
  ],
  "水瓶座皮蛋": [
    "Aquarius Dao",
    "물병자리다오"
  ],
  "水瓶座皮蛋气球": [
    "Aquarius Dao Balloon",
    "물병자리다오 풍선"
  ],
  "水符文": [
    "Water Rune",
    "물의 룬"
  ],
  "水精灵手杖": [
    "Water Fairy Cane",
    "워터엘프 지팡이"
  ],
  "水精灵气球": [
    "Water Elf Balloon",
    "물의요정 풍선"
  ],
  "水纹印迹": [
    "Water pattern Skid Mark",
    "물무늬스키드 마크"
  ],
  "水蓝炫光": [
    "Aqua Blue Aura",
    "물빛 오라"
  ],
  "永恒之枪 X": [
    "Eternal Spear X",
    "영원의 창 X"
  ],
  "永恒之枪头饰": [
    "Eternal Spear Headband",
    "영원의창 머리띠"
  ],
  "永恒之枪宠物": [
    "Eternal Spear Pet",
    "영원의 창 펫"
  ],
  "永恒之枪手杖": [
    "Eternal Gun Cane",
    "영원의 창 지팡이"
  ],
  "永恒之枪气球": [
    "Eternal Gun Balloon",
    "영원의 창 풍선"
  ],
  "求爱郁金香": [
    "Court Tulip",
    "코트 튤립"
  ],
  "求爱郁金香头饰": [
    "Court Tulip Headband",
    "사랑 고백 튤립 머리띠"
  ],
  "求爱郁金香气球": [
    "Court Tulip Balloon",
    "궁정 튤립 풍선"
  ],
  "求爱郁金香车PRO": [
    "Court Tulip Car PRO",
    "코트 튤립 카 PRO"
  ],
  "汉堡王": [
    "Burger King",
    "버거킹"
  ],
  "江湖传说箱": [
    "Jianghu Legend Box",
    "강호 전설 상자"
  ],
  "江湖宝石箱": [
    "Jianghu Gem Box",
    "강호 보석 상자"
  ],
  "江苏888车牌": [
    "Jiangsu 888 license plate",
    "장쑤성 888 번호판"
  ],
  "江西888车牌": [
    "Jiangxi 888 license plate",
    "장시 888 번호판"
  ],
  "汤圆": [
    "Glutinous Rice Balls",
    "찹쌀밥"
  ],
  "汤圆气球": [
    "Rice Ball Balloon",
    "찹쌀밥 풍선"
  ],
  "沃土符文": [
    "Rune of Fertile Soil",
    "비옥한 토양의 룬"
  ],
  "沙滩小屋背景": [
    "Beach Room Background",
    "해변 마이룸 배경"
  ],
  "沙漏气球": [
    "Hourglass Balloon",
    "모래시계 풍선"
  ],
  "沙漠主题气球": [
    "Desert Theme Balloon",
    "사막 테마 풍선"
  ],
  "沙漠小屋背景": [
    "Desert Room Background",
    "사막마이룸 배경"
  ],
  "沙漠狐狸": [
    "Desert Fox",
    "사막여우"
  ],
  "沙漠王子小乖": [
    "Desert Prince Uni",
    "사막왕자우니"
  ],
  "沙漠防尘镜": [
    "Desert Dust Mirror",
    "사막 먼지거울"
  ],
  "沙漠风暴炫光": [
    "Desert Storm Aura",
    "사막의 폭풍 오라"
  ],
  "沙砾宝石": [
    "Gravel Gem",
    "자갈 보석"
  ],
  "河北888车牌": [
    "Hebei 888 license plate",
    "허베이 888 번호판"
  ],
  "河南888车牌": [
    "Henan 888 license plate",
    "허난 888 번호판"
  ],
  "河南省第一气球": [
    "The No. 1 Balloon in Henan Province",
    "허난성 1위 풍선"
  ],
  "河豚": [
    "Pufferfish",
    "복어"
  ],
  "河豚气球": [
    "Pufferfish Balloon",
    "복어 풍선"
  ],
  "河马 Z7": [
    "Hippo Z7",
    "히포 Z7"
  ],
  "油条": [
    "Fried dough sticks",
    "튀긴 반죽 스틱"
  ],
  "油漆刷 X": [
    "Paint Brush X",
    "페인트 붓 X"
  ],
  "油漆刷印迹": [
    "Paint Brush Skid Mark",
    "Paint Brush스키드 마크"
  ],
  "油漆滚筒 V1": [
    "Paint Roller V1",
    "페인트 롤러 V1"
  ],
  "油漆滚筒 X": [
    "Paint Roller X",
    "페인트 롤러 X"
  ],
  "泊利内鲤鱼": [
    "Poline Carp",
    "폴린잉어"
  ],
  "法国宝石": [
    "FRENCH GEM",
    "프랑스 보석"
  ],
  "法老 HT": [
    "Pharaoh HT",
    "파라오 HT"
  ],
  "泡泡战士宝石": [
    "Bubble Warrior Gem",
    "버블 워리어 젬"
  ],
  "泡泡战士盒": [
    "Bubble Fighter Box",
    "버블 파이터 박스"
  ],
  "泡面头饰": [
    "Instant Noodles Headband",
    "즉석 라면 머리띠"
  ],
  "波利斯气球": [
    "Boris Balloon",
    "보리스 풍선"
  ],
  "波诺气球": [
    "Bono Balloon",
    "보노 풍선"
  ],
  "注射针筒": [
    "Injection Syringe",
    "주사 주사기"
  ],
  "泰坦 9": [
    "Titan 9",
    "타이탄 9"
  ],
  "泰坦 V1": [
    "Titan V1",
    "타이탄 V1"
  ],
  "泰坦领主卡片": [
    "Titan Lord Card",
    "타이탄 로드 카드"
  ],
  "泰坦马拉松 V1": [
    "Titan Marathon V1",
    "타이탄마라톤 V1"
  ],
  "泰迪熊气球": [
    "Teddy Bear Balloon",
    "테디베어 풍선"
  ],
  "泽因": [
    "Zeyin",
    "제인"
  ],
  "洋葱头饰": [
    "Onion Headband",
    "양파 머리띠"
  ],
  "洗刷刷": [
    "Scrubbing brush",
    "수세미"
  ],
  "洛基": [
    "Loki",
    "로키"
  ],
  "洛基护目镜": [
    "Loki Goggles",
    "로키 고글"
  ],
  "洛基气球": [
    "Loki Balloon",
    "로키 풍선"
  ],
  "洛基炫光": [
    "Loki Aura",
    "로키 오라"
  ],
  "洛奇印迹": [
    "Rocky Skid Mark",
    "Rocky스키드 마크"
  ],
  "洛奇小屋背景": [
    "Rocky Room Background",
    "Rocky마이룸 배경"
  ],
  "洛奇音乐盒": [
    "Rocky Music Box",
    "Rocky 오르골"
  ],
  "洛迪 X": [
    "Lodi X",
    "로디 X"
  ],
  "洛迪 X SE": [
    "Lodi X SE",
    "로디 X SE"
  ],
  "洛迪 X箱": [
    "Lodi X Box",
    "로디 X 박스"
  ],
  "洛迪喷漆": [
    "Lodi Paint",
    "로디 페인트"
  ],
  "洛迪宝石": [
    "Lodi Gem",
    "로디 젬"
  ],
  "洛迪敞篷跑车": [
    "Lodi Roadster",
    "로디 로드스터"
  ],
  "洛迪染色剂": [
    "Lodi Dye",
    "로디 염색약"
  ],
  "洛迪礼盒": [
    "Lodi Gift Box",
    "로디 선물상자"
  ],
  "活力四射的小乖": [
    "The vibrant Uni",
    "활기찬 우니"
  ],
  "活力四射的小乖 Toons": [
    "Vibrant Uni Toons",
    "활기찬 우니툰즈"
  ],
  "活力四射的小乖 X": [
    "Vibrant Uni X",
    "활기찬 우니 X"
  ],
  "活力四射的小乖 X test": [
    "Vibrant Uni X test",
    "에너지 넘치는 우니 X 테스트"
  ],
  "活动通行证": [
    "Event Pass",
    "이벤트 패스"
  ],
  "活泼月兔手杖": [
    "Lively Moon Rabbit Cane",
    "활기찬 달토끼 지팡이"
  ],
  "派对女款护目镜": [
    "Party Women’s Goggles",
    "파티 여성 스타일 고글"
  ],
  "派对男款护目镜": [
    "Party Men’s Goggles",
    "파티 남성 스타일 고글"
  ],
  "流放虎炫光": [
    "Exiled Tiger Aura",
    "추방된 호랑이 오라"
  ],
  "流星炫光": [
    "Meteor Aura",
    "메테 오라"
  ],
  "浅水鳐鱼": [
    "Shallow water ray",
    "얕은 물가오리"
  ],
  "浇水壶": [
    "Watering Kettle",
    "물주전자"
  ],
  "浓情棒棒糖气球": [
    "Love Lollipop Balloon",
    "Love Lollipop 풍선"
  ],
  "浙江888车牌": [
    "Zhejiang 888 license plate",
    "Zhejiang 888 번호판"
  ],
  "浣熊头饰": [
    "Raccoon Headband",
    "너구리 머리띠"
  ],
  "浪漫心形气球": [
    "Romantic Heart Balloon",
    "로맨틱 하트 모양 풍선"
  ],
  "浪漫粉色喷漆": [
    "Romantic Pink Paint",
    "로맨틱 핑크 페인트"
  ],
  "浪漫粉色染色剂": [
    "Romantic Pink Dye",
    "로맨틱핑크 염색약"
  ],
  "浪漫雨炫光": [
    "Romantic Rain Aura",
    "낭만비 오라"
  ],
  "海之旅者": [
    "Sea Traveler",
    "바다 여행자"
  ],
  "海南888车牌": [
    "Hainan 888 license plate",
    "하이난 888 번호판"
  ],
  "海姆冥界箱": [
    "Heim Underworld Chest",
    "하임 언더월드 상자"
  ],
  "海姆达尔": [
    "Heimdall",
    "헤임달"
  ],
  "海德拉": [
    "Hydra",
    "히드라"
  ],
  "海德拉 X": [
    "Hydra X",
    "히드라 X"
  ],
  "海德拉 X卡片": [
    "Hydra X Card",
    "히드라 X 카드"
  ],
  "海德拉 迅": [
    "Hydra XUN",
    "히드라 XUN"
  ],
  "海星头饰": [
    "Starfish Headband",
    "불가사리 머리띠"
  ],
  "海星护目镜": [
    "Starfish Goggles",
    "불가사리 고글"
  ],
  "海洋寻宝放大镜": [
    "Ocean treasure hunting magnifying glass",
    "바다 보물찾기 돋보기"
  ],
  "海洋寻宝放大镜气球": [
    "Ocean Treasure Hunt Magnifying Glass Balloon",
    "바다 보물찾기 돋보기 풍선"
  ],
  "海洋气球": [
    "Ocean Balloon",
    "바다 풍선"
  ],
  "海洋气球粉色款": [
    "Ocean Balloon Pink Model",
    "오션 풍선핑크"
  ],
  "海滩花衬衫": [
    "Beach Flower Shirt",
    "비치 플라워 셔츠"
  ],
  "海盗主题标志气球": [
    "Pirate Theme Logo Balloon",
    "해적 테마 로고 풍선"
  ],
  "海盗主题气球": [
    "Pirate Theme Balloon",
    "해적테마 풍선"
  ],
  "海盗吉米气球": [
    "Pirate Mobi Balloon",
    "해적모비 풍선"
  ],
  "海盗嘟嘟气球": [
    "Pirate Tutu Balloon",
    "해적투투 풍선"
  ],
  "海盗头饰": [
    "Pirate Headband",
    "해적 머리띠"
  ],
  "海盗宝宝": [
    "Pirate Bazzi",
    "해적배찌"
  ],
  "海盗宝石": [
    "Pirate Gem",
    "해적 보석"
  ],
  "海盗宝箱": [
    "Pirate Treasure Chest",
    "해적보물상자"
  ],
  "海盗宝藏": [
    "Pirate Treasure",
    "해적보물"
  ],
  "海盗宠物配件": [
    "Pirate Pet Accessories",
    "해적애완동물 액세서리"
  ],
  "海盗帽": [
    "Pirate Cap",
    "해적모자"
  ],
  "海盗帽头饰": [
    "Pirate Cap Headband",
    "해적hat 머리띠"
  ],
  "海盗懒乖": [
    "Pirate lazy",
    "해적Languai"
  ],
  "海盗手杖": [
    "Pirate Cane",
    "해적 지팡이"
  ],
  "海盗护目镜": [
    "Pirate Goggles",
    "해적 고글"
  ],
  "海盗方向盘": [
    "Pirate Steering Wheel",
    "해적 핸들"
  ],
  "海盗旗SR": [
    "Pirate Flag SR",
    "해적 Flag SR"
  ],
  "海盗旗手杖": [
    "Pirate Flag Cane",
    "해적 깃발 지팡이"
  ],
  "海盗气球": [
    "Pirate Balloon",
    "해적 풍선"
  ],
  "海盗炫光": [
    "Pirate Aura",
    "해적 오라"
  ],
  "海盗章鱼 V1": [
    "Pirate Octopus V1",
    "해적Octopus V1"
  ],
  "海盗船 Z7": [
    "Pirate Ship Z7",
    "해적Ship Z7"
  ],
  "海盗船炫光": [
    "Pirate Ship Aura",
    "해적 보트 오라"
  ],
  "海盗船长": [
    "Captain Lodumani",
    "로두마니 선장"
  ],
  "海盗船长宝石": [
    "Captain Lodumani Gem",
    "로두마니 선장 보석"
  ],
  "海盗船长宠物": [
    "Captain Lodumani Pet",
    "로두마니 선장 펫"
  ],
  "海盗船长气球": [
    "Captain Lodumani Balloon",
    "로두마니 선장 풍선"
  ],
  "海盗船长鲨鱼": [
    "Captain Lodumani Shark",
    "로두마니 선장상어"
  ],
  "海盗蓝蓝": [
    "Pirate Marid",
    "해적 마리드"
  ],
  "海盗讨伐宝石": [
    "Pirate conquers gems",
    "해적 보석 정복하기"
  ],
  "海盗车牌": [
    "Pirate license plate",
    "해적 번호판"
  ],
  "海盗领袖": [
    "Pirate Leader",
    "해적 우두머리"
  ],
  "海盗领袖气球": [
    "Pirate Leader Balloon",
    "해적 우두머리 풍선"
  ],
  "海蓝喷漆": [
    "Aquamarine Paint",
    "아쿠아마린 페인트"
  ],
  "海蓝染色剂": [
    "Ocean Blue Dye",
    "바다색 염색약"
  ],
  "海螺头饰": [
    "Conch Headband",
    "소라 머리띠"
  ],
  "海螺气球": [
    "Conch Balloon",
    "소라 풍선"
  ],
  "海豚 Z7": [
    "Dolphin Z7",
    "돌핀 Z7"
  ],
  "海豚 迅": [
    "Dolphin XUN",
    "돌고래 XUN"
  ],
  "海豚头饰": [
    "Dolphin Headband",
    "돌고래 머리띠"
  ],
  "海豚气球": [
    "Dolphin Balloon",
    "돌고래 풍선"
  ],
  "海贼护目镜": [
    "Pirate Goggles",
    "해적 고글"
  ],
  "海贼气球": [
    "Pirate Balloon",
    "해적 풍선"
  ],
  "海马宝宝气球": [
    "Baby Seahorse Balloon",
    "아기 해마 풍선"
  ],
  "海鲜拉面气球": [
    "Seafood Ramen Balloon",
    "해물라면 풍선"
  ],
  "海鲨炫光": [
    "Sea Shark Aura",
    "바다상어 오라"
  ],
  "海鸥头饰": [
    "Seagull Headband",
    "갈매기 머리띠"
  ],
  "海鸥护目镜": [
    "Seagull Goggles",
    "갈매기 고글"
  ],
  "涂卡笔手杖": [
    "Answer Sheet Marker Cane",
    "답안지 마킹펜 지팡이"
  ],
  "涂鸦 9": [
    "Graffiti 9",
    "그래피티 9"
  ],
  "涂鸦 V1": [
    "Graffiti V1",
    "그래피티 V1"
  ],
  "涂鸦 X": [
    "Graffiti X",
    "그래피티 X"
  ],
  "涂鸦 迅": [
    "Graffiti XUN",
    "그래피티 XUN"
  ],
  "涂鸦 迅、蒸汽火车 迅自选券": [
    "Graffiti XUN, steam train XUN self-selected coupon",
    "Graffiti XUN, 증기기관차 XUN 자체 선택 쿠폰"
  ],
  "涂鸦魔方": [
    "Graffiti Rubik’s Cube",
    "그래피티 루빅스 큐브"
  ],
  "涂鸦魔方气球": [
    "Graffiti Rubik’s Cube Balloon",
    "그래피티 루빅스 큐브 풍선"
  ],
  "消消乐代币": [
    "Xiaoxiaole Token",
    "Xiaoxiaole 토큰"
  ],
  "消消乐白银礼盒": [
    "Xiaoxiaole Silver Gift Box",
    "Xiaoxiaole 실버 선물 상자"
  ],
  "消消乐钢铁礼盒": [
    "Xiaoxiaole Steel Gift Box",
    "Xiaoxiaole 강철 선물 상자"
  ],
  "消消乐钻石礼盒": [
    "Xiaoxiaole Diamond Gift Box",
    "Xiaoxiaole 다이아몬드 선물 상자"
  ],
  "消消乐黄金礼盒": [
    "Xiaoxiaole Gold Gift Box",
    "Xiaoxiaole 금 선물 상자"
  ],
  "消消乐黄铜礼盒": [
    "Xiaoxiaole Brass Gift Box",
    "Xiaoxiaole 황동 선물 상자"
  ],
  "消防车 9": [
    "Fire Truck 9",
    "소방차 9"
  ],
  "消防车 Z7": [
    "Fire Truck Z7",
    "소방차 Z7"
  ],
  "润肤露气球": [
    "Balloon Body Lotion",
    "바디로션 풍선"
  ],
  "淡粉红喷漆": [
    "Light Pink Paint",
    "라이트 핑크 페인트"
  ],
  "淡粉红染色剂": [
    "Light Pink Dye",
    "라이트 핑크 염색약"
  ],
  "淡紫色喷漆": [
    "Lilac Paint",
    "라일락 페인트"
  ],
  "淡紫色染色剂": [
    "Lavender Dye",
    "라벤더 염색약"
  ],
  "淡绿色喷漆": [
    "Light Green Paint",
    "연두색 페인트"
  ],
  "淡绿色染色剂": [
    "Light Green Dye",
    "연두색 염색약"
  ],
  "淡黄色喷漆": [
    "Light Yellow Paint",
    "연한 노란색 페인트"
  ],
  "淡黄色染色剂": [
    "Light yellow Dye",
    "연황색 염색약"
  ],
  "深切信任凭证": [
    "Deep Trust Certificate",
    "깊은 신뢰 인증서"
  ],
  "深海灯笼鱼头饰": [
    "Deep Sea Lanternfish Headband",
    "심해 아귀 머리띠"
  ],
  "深海精粹": [
    "Deep Sea Essence",
    "심해의 정수"
  ],
  "深海鲨": [
    "Deep Sea Shark",
    "심해상어"
  ],
  "深海鳐鱼": [
    "Deep Sea Ray",
    "심해 가오리"
  ],
  "深渊之都小屋背景": [
    "Abyss City Room Background",
    "City of the Abyss 마이룸 배경"
  ],
  "深渊追踪者": [
    "Abyss Tracker",
    "심연 추적기"
  ],
  "深渊追踪者护目镜": [
    "Abyss Tracker Goggles",
    "Abyss Tracker 고글"
  ],
  "深紫喷漆": [
    "Dark Purple Paint",
    "짙은 보라색 페인트"
  ],
  "深紫染色剂": [
    "Dark Purple Dye",
    "다크 퍼플 염색약"
  ],
  "深蓝喷漆": [
    "Dark Blue Paint",
    "다크블루 페인트"
  ],
  "深蓝染色剂": [
    "Dark Blue Dye",
    "다크블루 염색약"
  ],
  "混天绫印迹": [
    "Huntian Ling Skid Mark",
    "Huntian Ling스키드 마크"
  ],
  "混天绫炫光": [
    "Huntian Ling Aura",
    "Huntian Ling 오라"
  ],
  "混战红色护目镜": [
    "Melee Red Goggles",
    "Melee Red 고글"
  ],
  "混战蓝色护目镜": [
    "Melee Blue Goggles",
    "Melee Blue 고글"
  ],
  "清明手杖": [
    "Qingming Cane",
    "청명절 지팡이"
  ],
  "清明节气球": [
    "Qingming Festival Balloon",
    "청명절 풍선"
  ],
  "清明节炫光": [
    "Qingming Festival Aura",
    "청명절 오라"
  ],
  "清洁刷": [
    "Cleaning Brush",
    "청소용 브러시"
  ],
  "清洁刷头饰": [
    "Cleaning Brush Headband",
    "청소브러시 머리띠"
  ],
  "游乐园兑换券": [
    "Amusement Park Voucher",
    "놀이공원 이용권"
  ],
  "游侠 9": [
    "Ranger 9",
    "레인저 9"
  ],
  "游侠 9（网吧）": [
    "Yangxia 9 (Internet Cafe)",
    "양샤9(인터넷카페)"
  ],
  "游侠 HT": [
    "Ranger HT",
    "레인저 HT"
  ],
  "游侠 HT Black": [
    "Ranger HT Black",
    "레인저 HT 블랙"
  ],
  "游侠 SR": [
    "Ranger SR",
    "레인저 SR"
  ],
  "游侠 SR-R": [
    "Ranger SR-R",
    "레인저 SR-R"
  ],
  "游侠 V1": [
    "Yangxia V1",
    "양샤 V1"
  ],
  "游侠 X": [
    "Ranger X",
    "레인저 X"
  ],
  "游侠 X卡片": [
    "Ranger X Card",
    "레인저 X 카드"
  ],
  "游侠 Z7+": [
    "Yangxia Z7+",
    "양시아 Z7+"
  ],
  "游侠SR XE": [
    "Ranger SR XE",
    "레인저 SR XE"
  ],
  "游侠Z7+引擎": [
    "Yangxia Z7+ Engine",
    "양샤 Z7+ 엔진"
  ],
  "游侠Z7+车体": [
    "Yangxia Z7+ body",
    "양샤 Z7+ 본체"
  ],
  "游侠Z7+车灯": [
    "Youxia Z7+ Car Lights",
    "Youxia Z7+ 자동차 조명"
  ],
  "游侠Z7+轮胎": [
    "Yangxia Z7+ Tires",
    "양샤 Z7+ 타이어"
  ],
  "游轮头饰": [
    "Cruise Headband",
    "유람선 머리띠"
  ],
  "游轮车牌": [
    "Cruise ship license plate",
    "유람선 번호판"
  ],
  "湖北888车牌": [
    "Hubei 888 license plate",
    "후베이 888 번호판"
  ],
  "湖南888车牌": [
    "Hunan 888 license plate",
    "후난 888 번호판"
  ],
  "湖南省第一气球": [
    "The No. 1 Balloon in Hunan Province",
    "후난성 1위 풍선"
  ],
  "湖蓝喷漆": [
    "Lake Blue Paint",
    "레이크블루 페인트"
  ],
  "湖蓝染色剂": [
    "Lake Blue Dye",
    "레이크블루 염색약"
  ],
  "湛蓝幸运小锅": [
    "Blue Lucky Pot",
    "파란 행운의 냄비"
  ],
  "湛蓝幸运手套": [
    "Blue Lucky Gloves",
    "파란색 행운의 장갑"
  ],
  "湛蓝齿轮": [
    "Azure Gear",
    "애저 기어"
  ],
  "湛蓝齿轮底座": [
    "Azure gear base",
    "Azure 기어 베이스"
  ],
  "源代码 X": [
    "Source code X",
    "소스코드 X"
  ],
  "源代码 X卡片": [
    "Source Code X Card",
    "소스코드 X 카드"
  ],
  "源代码 X齿轮": [
    "Source Code X Gear",
    "소스 코드 X 기어"
  ],
  "源代码 X齿轮气球": [
    "Source Code X Gear Balloon",
    "소스코드 X 기어 풍선"
  ],
  "滑雪手杖": [
    "Ski Cane",
    "스키 지팡이"
  ],
  "滑雪板 X": [
    "Skis X",
    "스키 X"
  ],
  "滚动水炸弹气球": [
    "Rolling Water Bomb Balloon",
    "롤링 워터밤 풍선"
  ],
  "滚筒洗衣机气球": [
    "Top washing machine Balloon",
    "탑 로딩 세탁기 풍선"
  ],
  "满分护目镜": [
    "Full score Goggles",
    "전체 점수 고글"
  ],
  "满头大汗的胖墩": [
    "Kephi sweating profusely",
    "땀 흘리는 케피"
  ],
  "满头大汗的胖墩 Toons": [
    "Sweating Kephi Toons",
    "땀 흘리는 케피 툰즈"
  ],
  "满头大汗的胖墩 X": [
    "Sweating Kephi X",
    "땀 흘리는 케피 X"
  ],
  "满头大汗的胖墩 X test": [
    "Sweating Kephi X test",
    "땀 흘리는 케피 X 테스트"
  ],
  "满月": [
    "Full Moon",
    "보름달"
  ],
  "满月宝珠": [
    "Full Moon Orb",
    "보름달 오브"
  ],
  "满月气球": [
    "Full Moon Balloon",
    "보름달 풍선"
  ],
  "满月炫光": [
    "Full Moon Aura",
    "보름달 오라"
  ],
  "满月碎片": [
    "Full Moon Fragment",
    "보름달 조각"
  ],
  "满月礼盒": [
    "Full Moon Gift Box",
    "보름달 선물 상자"
  ],
  "满月箱": [
    "Full Moon Box",
    "보름달 상자"
  ],
  "滴哒出租车 9": [
    "Dida Taxi 9",
    "디다택시 9"
  ],
  "滴哒出租车 9（网吧）": [
    "Dida Taxi 9 (Internet Cafe)",
    "디다택시9 (인터넷카페)"
  ],
  "滴哒出租车仪表盘": [
    "Dida Taxi Dashboard",
    "디다 택시 대시보드"
  ],
  "滴哒出租车头饰": [
    "Dida Taxi Headband",
    "디다 택시 머리띠"
  ],
  "滴哒出租车气球": [
    "Dida Taxi Balloon",
    "디다택시 풍선"
  ],
  "漂移": [
    "Drift",
    "드리프트"
  ],
  "漂移头饰": [
    "Drift Headband",
    "드리프트 머리띠"
  ],
  "漂移莱恩": [
    "Drift Ryan",
    "드리프트라이언"
  ],
  "漆黑雷兽 V1": [
    "Pitch Black Thunder Beast V1",
    "칠흑의 썬더 비스트 V1"
  ],
  "漆黑雷兽 迅": [
    "Pitch Black Thunder Beast XUN",
    "칠흑의 천둥수 XUN"
  ],
  "漆黑雷兽黑色喷漆": [
    "Pitch Black Thunder Beast Black Paint",
    "Pitch Black 썬더비스트 블랙 페인트"
  ],
  "漆黑雷兽黑色染色剂": [
    "Jet Black Thunder Beast Black Dye",
    "Pitch Black Thunder Beast Black 염색약"
  ],
  "漫不经心的宝宝": [
    "Careless Bazzi",
    "부주의한 배찌"
  ],
  "漫不经心的宝宝 Toons": [
    "Careless Bazzi Toons",
    "부주의한 배찌 툰즈"
  ],
  "漫不经心的宝宝 X": [
    "Careless Bazzi X",
    "무심한 배찌 X"
  ],
  "漫不经心的宝宝 X test": [
    "Careless Bazzi X test",
    "부주의 배찌 X 테스트"
  ],
  "漫不经心的宝宝（网吧）": [
    "Careless Bazzi (Internet Cafe)",
    "경심 배찌 (인터넷 카페)"
  ],
  "潘多拉猴": [
    "Pandora Monkey",
    "판도라 원숭이"
  ],
  "潘多拉贡印迹": [
    "Pandoragon Skid Mark",
    "Pandoragon스키드 마크"
  ],
  "潜水护目镜": [
    "Diving Goggles",
    "다이빙 고글"
  ],
  "潜水艇气球": [
    "Submarine Balloon",
    "잠수함 풍선"
  ],
  "潜水镜": [
    "Diving Goggles",
    "다이빙 고글"
  ],
  "激光剑": [
    "Laser Sword",
    "레이저 검"
  ],
  "激光增透镜": [
    "Laser Augmented Lens",
    "레이저 증강 렌즈"
  ],
  "激光头饰": [
    "Laser Headband",
    "레이저 머리띠"
  ],
  "火宝石": [
    "Fire Gem",
    "파이어 젬"
  ],
  "火尖枪手杖": [
    "Fire Point Cane",
    "Fire Point Spear 지팡이"
  ],
  "火柴手杖": [
    "Matchstick Cane",
    "성냥 지팡이"
  ],
  "火烈鸟太阳镜": [
    "Flamingo Sunglasses",
    "플라밍고 선글라스"
  ],
  "火焰恶魔头饰": [
    "Fire Demon Headband",
    "불귀마 머리띠"
  ],
  "火焰气息头饰": [
    "Fire Breath Headband",
    "불꽃숨결 머리띠"
  ],
  "火焰炫光": [
    "Flame Aura",
    "플레임 오라"
  ],
  "火狐面具气球": [
    "Firefox Mask Balloon",
    "파이어폭스 마스크 풍선"
  ],
  "火精灵气球": [
    "Fire Elf Balloon",
    "불의 정령 풍선"
  ],
  "火红幸运星气球": [
    "Fiery Red Lucky Star Balloon",
    "불타오르는 빨간 행운의 별 풍선"
  ],
  "火红炫光": [
    "Fiery Red Aura",
    "Fiery Red 오라"
  ],
  "火红玫瑰花": [
    "Fiery Red Rose",
    "불타는 붉은 장미"
  ],
  "火花游戏印迹": [
    "Spark Game Skid Mark",
    "Spark Games스키드 마크"
  ],
  "火车岔道口头饰": [
    "Train crossing Headband",
    "철도 분기점 머리띠"
  ],
  "火车旅行": [
    "Train Travel",
    "기차 여행"
  ],
  "灭世 9": [
    "Destroy the World 9",
    "세계9 파괴하기"
  ],
  "灯泡头饰": [
    "Lamp Headband",
    "전구 머리띠"
  ],
  "灯笼": [
    "Lantern",
    "랜턴"
  ],
  "灯笼宝石": [
    "Lantern Gem",
    "랜턴 보석"
  ],
  "灯笼鱼 HT+": [
    "Lantern Fish HT+",
    "랜턴피쉬 HT+"
  ],
  "灯笼鱼HT-R": [
    "Lanternfish HT-R",
    "랜턴피시 HT-R"
  ],
  "灰太狼 Z7": [
    "Wolffy Z7",
    "회태랑 Z7"
  ],
  "灰太狼脚印气球": [
    "Wolffy Footprint Balloon",
    "회태랑Footprints 풍선"
  ],
  "灰太狼车牌": [
    "Wolffy license plate",
    "회태랑 번호판"
  ],
  "灰色十字方向盘": [
    "Gray cross steering wheel",
    "그레이 크로스 핸들"
  ],
  "灵动敞篷跑车": [
    "Smart roadster",
    "스마트 로드스터"
  ],
  "灵动车牌": [
    "Smart license plate",
    "스마트 번호판"
  ],
  "炫光箱": [
    "Aura Box",
    "오라박스"
  ],
  "炭黑喷漆": [
    "Carbon Black Paint",
    "카본블랙 페인트"
  ],
  "炭黑染色剂": [
    "Carbon Black Dye",
    "카본블랙 염색약"
  ],
  "炮塔气球": [
    "Turret Balloon",
    "포탑 풍선"
  ],
  "炸弹机器人头饰": [
    "Bomb Robot Headband",
    "폭탄 로봇 머리띠"
  ],
  "炸酱面气球": [
    "Jajangmyeon Balloon",
    "자장면 풍선"
  ],
  "炸鸡手杖": [
    "Fried Chicken Cane",
    "후라이드치킨 지팡이"
  ],
  "炸鸡气球": [
    "Fried Chicken Balloon",
    "후라이드치킨 풍선"
  ],
  "点心派头饰": [
    "Dim Sum Pie Headband",
    "간식 파이 머리띠"
  ],
  "点心派气球": [
    "Dessert Balloon",
    "딤섬파이 풍선"
  ],
  "点点头饰": [
    "Diandian Headband",
    "Diandian 머리띠"
  ],
  "烈焰升级套件": [
    "Flame Upgrade Kit",
    "Flame 업그레이드 키트"
  ],
  "烈焰贴花": [
    "Flame Decal",
    "불꽃 데칼"
  ],
  "烈焰飞侠PRO": [
    "Flame Flying Hero PRO",
    "불꽃비행 히어로 PRO"
  ],
  "烈焰马拉松 V1": [
    "Flame Marathon V1",
    "플레임마라톤 V1"
  ],
  "烈焰马拉松 V1 圣诞版": [
    "Flame Marathon V1 Christmas Edition",
    "화염 마라톤 V1 크리스마스 에디션"
  ],
  "烈焰马拉松 V1卡片": [
    "Fire Marathon V1 Card",
    "화염 마라톤 V1 카드"
  ],
  "烈焰马拉松 迅": [
    "Flame Marathon XUN",
    "화염 마라톤 XUN"
  ],
  "烈焰龙车 V1": [
    "Fire Dragon Cart V1",
    "파이어 드래곤 카트 V1"
  ],
  "烈焰龙车 迅": [
    "Flame Dragon Cart XUN",
    "화룡 수레 XUN"
  ],
  "烘烤面包气球": [
    "Bake Bread Balloon",
    "빵을 구워요 풍선"
  ],
  "烙铁 HT": [
    "Soldering Iron HT",
    "납땜인두HT"
  ],
  "烟花炫光": [
    "Fireworks Aura",
    "불꽃 오라"
  ],
  "烟花车牌": [
    "Fireworks License Plate",
    "불꽃놀이 번호판"
  ],
  "烤香肠气球": [
    "Grilled Sausage Balloon",
    "구운 소시지 풍선"
  ],
  "热带斑纹鱼气球": [
    "Tropical striped fish Balloon",
    "열대줄무늬 물고기 풍선"
  ],
  "热带芒果气球": [
    "Tropical Mango Balloon",
    "열대망고 풍선"
  ],
  "热恋头饰": [
    "Love Headband",
    "열애 머리띠"
  ],
  "热恋护目镜": [
    "Love Goggles",
    "사랑에 빠졌어요 고글"
  ],
  "热恋气球": [
    "Love Balloon",
    "사랑 풍선"
  ],
  "热情玫瑰": [
    "Passionate Rose",
    "열정의 장미"
  ],
  "热情玫瑰头饰": [
    "Passionate Rose Headband",
    "열정의 장미 머리띠"
  ],
  "热情玫瑰气球": [
    "Passionate Rose Balloon",
    "열정의 장미 풍선"
  ],
  "热情玫瑰车PRO": [
    "Passionate Rose Car PRO",
    "열정의 로즈카 PRO"
  ],
  "热火气球": [
    "Heat Balloon",
    "열 풍선"
  ],
  "热狗": [
    "Hot Dog",
    "핫도그"
  ],
  "热血·火头饰": [
    "Hotblood Huo Headband",
    "열혈 훠 머리띠"
  ],
  "热血气球": [
    "Hot-Blooded Balloon",
    "열혈 풍선"
  ],
  "热门商品打折券": [
    "Discount coupons for popular products",
    "인기상품 할인쿠폰"
  ],
  "热门道具八折券": [
    "20% off coupon for popular props",
    "인기 소품 20% 할인 쿠폰"
  ],
  "焊接面具护目镜": [
    "Welding Mask Goggles",
    "용접마스크 고글"
  ],
  "煎蛋车牌": [
    "Omelette license plate",
    "오믈렛 번호판"
  ],
  "煎饼（三国版）": [
    "Pancake (Three Kingdoms Edition)",
    "팬케이크(삼국지편)"
  ],
  "煎饼（秦汉版）": [
    "Jianbing (Qin and Han version)",
    "Jianbing (진과 한 버전)"
  ],
  "熊娃娃": [
    "Bear Doll",
    "곰인형"
  ],
  "熊宝宝气球": [
    "Bear Bazzi Balloon",
    "곰 배찌 풍선"
  ],
  "熊猫 9": [
    "Panda 9",
    "팬더 9"
  ],
  "熊猫 HT+": [
    "Panda HT+",
    "팬더 HT+"
  ],
  "熊猫 Z7": [
    "Panda Z7",
    "팬더 Z7"
  ],
  "熊猫 Z7 IE": [
    "Panda Z7 IE",
    "팬더 Z7 IE"
  ],
  "熊猫 迅": [
    "Panda XUN",
    "판다 XUN"
  ],
  "熊猫HT+升级礼盒": [
    "Panda HT+ upgrade gift box",
    "Panda HT+ 업그레이드 선물 상자"
  ],
  "熊猫Z7无限券": [
    "Panda Z7 Unlimited Coupon",
    "Panda Z7 무제한 쿠폰"
  ],
  "熊猫头饰": [
    "Panda Headband",
    "Panda 머리띠"
  ],
  "熊猫宝宝": [
    "Panda Cub",
    "아기 판다"
  ],
  "熊猫小屋背景": [
    "Panda Room Background",
    "팬더 마이룸 배경"
  ],
  "熊猫气球": [
    "Panda Balloon",
    "팬더 풍선"
  ],
  "熊猫礼盒": [
    "Panda Gift Box",
    "팬더 선물 상자"
  ],
  "熊猫脚印印迹": [
    "Panda Paw Skid Mark",
    "판다 발자국 스키드 마크"
  ],
  "熊猫贴花": [
    "Panda Decal",
    "팬더 데칼"
  ],
  "熊猫踏青炫光": [
    "Panda outing in Aura",
    "팬더의 나들이 오라"
  ],
  "熊猫车 G3": [
    "Panda Car G3",
    "팬더카 G3"
  ],
  "熊猫车 PRO": [
    "Panda Car PRO",
    "팬더카 PRO"
  ],
  "熊猫车SR": [
    "Panda Car SR",
    "팬더카 SR"
  ],
  "熊猫车牌": [
    "Panda license plate",
    "팬더 번호판"
  ],
  "熊猫阿凯": [
    "Panda Akai",
    "팬더 아카이"
  ],
  "熊猫零食箱": [
    "Panda Snack Box",
    "팬더 스낵박스"
  ],
  "熊猫骑士": [
    "Panda Knight",
    "팬더기사"
  ],
  "熊猫骑士团十字架": [
    "Panda Knight Cross",
    "팬더 기사 크로스"
  ],
  "熊猫骑士团团徽": [
    "Panda Knight emblem",
    "판다 기사연대 휘장"
  ],
  "熊猫骑士团头饰": [
    "Panda Knights Headband",
    "판다 기사단 머리띠"
  ],
  "熊蹄印迹": [
    "Bear Paw Skid Mark",
    "곰 발자국 스키드 마크"
  ],
  "熔岩 9": [
    "Lava 9",
    "라바 9"
  ],
  "熔岩 9（网吧）": [
    "Lava 9 (Internet Cafe)",
    "라바9(인터넷카페)"
  ],
  "熔岩 V1": [
    "Lava V1",
    "라바 V1"
  ],
  "熔岩 X": [
    "Lava X",
    "라바 X"
  ],
  "熔岩 迅": [
    "Lava XUN",
    "라바 XUN"
  ],
  "燃情赛道惊喜礼包": [
    "Surprise gift pack for the burning track",
    "버닝 트랙을 위한 깜짝 선물 팩"
  ],
  "燃情赛道超级礼包": [
    "Burning Track Super Gift Pack",
    "버닝 트랙 슈퍼 선물 팩"
  ],
  "燃烧加速宝箱": [
    "Burning Acceleration Treasure Chest",
    "불타는 가속 보물 상자"
  ],
  "燃烧星星锤": [
    "Burning Star Hammer",
    "버닝 스타 해머"
  ],
  "燃烧箱": [
    "Combustion Box",
    "연소 상자"
  ],
  "燕尾服奇奇": [
    "Tuxedo Kiki",
    "턱시도 키키"
  ],
  "燕尾服奇奇宠物": [
    "Tuxedo Kiki Pet",
    "턱시도 키키 펫"
  ],
  "爆烈 9": [
    "Burst 9",
    "버스트 9"
  ],
  "爆烈 9（网吧）": [
    "Burst 9 (Internet Cafe)",
    "버스트 9 (인터넷 카페)"
  ],
  "爆烈 C1": [
    "Burst C1",
    "버스트 C1"
  ],
  "爆烈 E2": [
    "Burst E2",
    "버스트 E2"
  ],
  "爆烈 G3": [
    "Burst G3",
    "버스트 G3"
  ],
  "爆烈 HT": [
    "Burst HT",
    "버스트 HT"
  ],
  "爆烈 HT+": [
    "Burst HT+",
    "버스트 HT+"
  ],
  "爆烈 HT+ Black": [
    "Burst HT+ Black",
    "버스트 HT+ 블랙"
  ],
  "爆烈 HT+B Black": [
    "Burst HT+B Black",
    "버스트 HT+B 블랙"
  ],
  "爆烈 HT+C White": [
    "Burst HT+C White",
    "버스트 HT+C 화이트"
  ],
  "爆烈 HT+S Black": [
    "Burst HT+S Black",
    "버스트 HT+S 블랙"
  ],
  "爆烈 HT-S": [
    "Burst HT-S",
    "버스트 HT-S"
  ],
  "爆烈 PRO": [
    "Burst PRO",
    "버스트 PRO"
  ],
  "爆烈 R4": [
    "Burst R4",
    "버스트 R4"
  ],
  "爆烈 SRX V1": [
    "Burst SRX V1",
    "버스트 SRX V1"
  ],
  "爆烈 SRX V1卡片": [
    "Burst SRX V1 Card",
    "버스트 SRX V1 카드"
  ],
  "爆烈 V1": [
    "Burst V1",
    "버스트 V1"
  ],
  "爆烈 V1卡片": [
    "Burst V1 Card",
    "버스트 V1 카드"
  ],
  "爆烈 X": [
    "Burst X",
    "버스트 X"
  ],
  "爆烈 X LE": [
    "Burst X LE",
    "버스트 X LE"
  ],
  "爆烈 X 升级箱": [
    "Burst X Upgrade Box",
    "버스트 X 업그레이드 박스"
  ],
  "爆烈 X头饰": [
    "Burst X Headband",
    "버스트 X 머리띠"
  ],
  "爆烈 X手杖": [
    "Burst X Cane",
    "버스트 X 지팡이"
  ],
  "爆烈 X气球": [
    "Burst X Balloon",
    "버스트 X 풍선"
  ],
  "爆烈 X炫光": [
    "Burst X Aura",
    "버스트 X 오라"
  ],
  "爆烈 X箱": [
    "Burst X Box",
    "버스트 X 상자"
  ],
  "爆烈 Z7": [
    "Burst Z7",
    "버스트 Z7"
  ],
  "爆烈 迅": [
    "Burst XUN",
    "버스트 XUN"
  ],
  "爆烈 迅箱": [
    "Burst XUN Box",
    "버스트 XUN 상자"
  ],
  "爆烈HT+升级部件": [
    "Burst HT+ Upgrade Parts",
    "버스트HT+업그레이드 부품"
  ],
  "爆烈PRO限量版": [
    "Burst PRO Limited Edition",
    "버스트PRO 한정판"
  ],
  "爆烈SR": [
    "Burst SR",
    "버스트SR"
  ],
  "爆烈SR-Z": [
    "Burst SR-Z",
    "버스트SR-Z"
  ],
  "爆烈SR无限券": [
    "Burst SR Unlimited Coupon",
    "버스트SR 무제한 쿠폰"
  ],
  "爆烈礼盒": [
    "Burst Gift Box",
    "버스트선물상자"
  ],
  "爆破 X": [
    "Explosion X",
    "폭발X"
  ],
  "爆破 X卡片": [
    "Explosion X Card",
    "폭발 X 카드"
  ],
  "爆竹手杖": [
    "Firecracker Cane",
    "폭죽 지팡이"
  ],
  "爆竹星炫": [
    "Firecracker Star Hyun",
    "폭죽스타현"
  ],
  "爆竹炫光": [
    "Firecracker Aura",
    "폭죽 오라"
  ],
  "爆米花气球": [
    "Popcorn Balloon",
    "팝콘 풍선"
  ],
  "爆龙SR": [
    "Explosive Dragon SR",
    "폭발성 드래곤 SR"
  ],
  "爱-表情气球": [
    "Love-Emoji Balloon",
    "사랑이모티콘 풍선"
  ],
  "爱之心-E": [
    "Heart of Love-E",
    "사랑의 마음-E"
  ],
  "爱之心-E气球": [
    "Heart of Love-E Balloon",
    "Heart of Love-이 풍선"
  ],
  "爱之心-L": [
    "Heart of Love-L",
    "하트 오브 러브-L"
  ],
  "爱之心-L气球": [
    "Heart of Love-L Balloon",
    "Heart of Love-엘 풍선"
  ],
  "爱之心-O": [
    "Heart of Love-O",
    "사랑의 마음-O"
  ],
  "爱之心-O气球": [
    "Heart of Love-O Balloon",
    "사랑의 마음-오 풍선"
  ],
  "爱之心-V": [
    "Heart of Love-V",
    "하트 오브 러브-V"
  ],
  "爱之心-V气球": [
    "Heart of Love-V Balloon",
    "Heart of Love - 브이 풍선"
  ],
  "爱之炫光": [
    "Love Aura",
    "사랑 오라"
  ],
  "爱国者SR": [
    "Patriot SR",
    "패트리어트 SR"
  ],
  "爱国者头饰": [
    "Patriot Headband",
    "Patriot 머리띠"
  ],
  "爱国者导弹A型": [
    "Patriot Missile Type A",
    "패트리어트 미사일 A형"
  ],
  "爱国者导弹B型": [
    "Patriot Missile Type B",
    "패트리어트 미사일 B형"
  ],
  "爱国者气球": [
    "Patriot Balloon",
    "애국자 풍선"
  ],
  "爱国者车牌": [
    "Patriot license plate",
    "애국자 번호판"
  ],
  "爱心告白头饰": [
    "Love Confession Headband",
    "사랑의 고백 머리띠"
  ],
  "爱心告白气球": [
    "Love Confession Balloon",
    "사랑의 고백 풍선"
  ],
  "爱心囍手杖": [
    "Double Happiness Heart Cane",
    "쌍희 하트 지팡이"
  ],
  "爱心头饰": [
    "Love Headband",
    "사랑 머리띠"
  ],
  "爱心巧克力气球": [
    "Love Chocolate Balloon",
    "러브 초콜릿 풍선"
  ],
  "爱心护目镜": [
    "Love Goggles",
    "사랑 고글"
  ],
  "爱心杯气球": [
    "Love Cup Balloon",
    "러브컵 풍선"
  ],
  "爱心棒棒糖手杖": [
    "Love Lollipop Cane",
    "Love Lollipop 지팡이"
  ],
  "爱心石": [
    "Heart Stone",
    "하트 돌"
  ],
  "爱心石气球": [
    "Heart Stone Balloon",
    "하트 돌 풍선"
  ],
  "爱心糖果头饰": [
    "Love Candy Headband",
    "Love Candy 머리띠"
  ],
  "爱心糖果手杖": [
    "Love Candy Cane",
    "Love Candy 지팡이"
  ],
  "爱心糖果气球": [
    "Love Candy Balloon",
    "러브캔디 풍선"
  ],
  "爱心翅膀头饰": [
    "Love Wings Headband",
    "Love Wings 머리띠"
  ],
  "爱情印迹": [
    "Love Skid Mark",
    "Love스키드 마크"
  ],
  "爱情圆圆护目镜": [
    "Love Round Goggles",
    "사랑은 둥글다 고글"
  ],
  "爱情礼盒": [
    "Love Gift Box",
    "사랑의 선물 상자"
  ],
  "爱情礼盒-暗": [
    "Love Gift Box-Dark",
    "사랑의 선물상자-다크"
  ],
  "爱情魔杖": [
    "Love Wand",
    "사랑의 지팡이"
  ],
  "爱情魔法棒": [
    "Love Magic Wand",
    "사랑의 마술봉"
  ],
  "爱斯基摩服饰": [
    "Eskimo Clothing",
    "에스키모 의류"
  ],
  "爱满暖冬气球": [
    "Love and warm winter Balloon",
    "사랑하고 따뜻한 겨울 풍선"
  ],
  "爱的祝福": [
    "Blessings of love",
    "사랑의 축복"
  ],
  "牙刷手杖": [
    "Toothbrush Cane",
    "칫솔 지팡이"
  ],
  "牙膏头饰": [
    "Toothpaste Headband",
    "치약 머리띠"
  ],
  "牛 熊猫 HT+": [
    "Cow Panda HT+",
    "소 팬더 HT+"
  ],
  "牛仔服雯雯": [
    "Denim Wenwen",
    "데님웨어원원"
  ],
  "牛仔绳手杖": [
    "Denim Rope Cane",
    "데님 로프 지팡이"
  ],
  "牛奶棒棒糖": [
    "Milk Lollipop",
    "우유 롤리팝"
  ],
  "牛郎皮蛋气球": [
    "Cowherd Dao Balloon",
    "견우다오 풍선"
  ],
  "牡丹花头饰": [
    "Peony Headband",
    "모란 머리띠"
  ],
  "牡丹花手杖": [
    "Peony Cane",
    "모란 지팡이"
  ],
  "特别版宝石": [
    "Special Edition Gem",
    "스페셜 에디션 보석"
  ],
  "特别的树枝": [
    "Special branch",
    "특별점"
  ],
  "特制白色轮胎": [
    "Special White Tires",
    "스페셜 화이트 타이어"
  ],
  "特制紫色轮胎": [
    "Special Purple Tires",
    "특수 보라색 타이어"
  ],
  "特制绿色轮胎": [
    "Special green tire",
    "스페셜 그린 타이어"
  ],
  "特制蓝色轮胎": [
    "Special Blue Tires",
    "스페셜 블루 타이어"
  ],
  "特制黄色轮胎": [
    "Special Yellow Tires",
    "특수 노란색 타이어"
  ],
  "特制黑色轮胎": [
    "Special Black Tires",
    "스페셜 블랙 타이어"
  ],
  "特勤战士": [
    "Special Service Soldier",
    "특무병사"
  ],
  "特勤战车SR": [
    "Special Service Tank SR",
    "특별 서비스 탱크 SR"
  ],
  "特快运送车 V1": [
    "Express delivery vehicle V1",
    "특급배송 차량 V1"
  ],
  "特快配送员": [
    "Express Delivery Person",
    "속달 배달원"
  ],
  "特殊名字喷漆": [
    "Special name Paint",
    "특별명 페인트"
  ],
  "特殊折扣券": [
    "Special Discount Coupon",
    "특별 할인 쿠폰"
  ],
  "特殊通行证": [
    "Special Pass",
    "스페셜 패스"
  ],
  "特殊通行证箱": [
    "Special Pass Box",
    "스페셜 패스박스"
  ],
  "特级加速器": [
    "Super accelerator",
    "슈퍼액셀러레이터"
  ],
  "特级安全轮胎": [
    "Super safety tires",
    "슈퍼안전 타이어"
  ],
  "特级龟龟": [
    "Super turtle",
    "슈퍼 거북이"
  ],
  "特隆头饰": [
    "Tron Headband",
    "트론 머리띠"
  ],
  "特隆手杖": [
    "Tron Cane",
    "트론 지팡이"
  ],
  "特隆护目镜": [
    "Tron Goggles",
    "트론 고글"
  ],
  "特隆极光翼": [
    "Tron Aurora Wing",
    "트론 오로라 윙"
  ],
  "特隆飞空轮": [
    "Tron Hover Wheel",
    "트론 비행 바퀴"
  ],
  "犯困的鲤鱼": [
    "Sleepy carp",
    "졸린 잉어"
  ],
  "狂啸野兽炫光": [
    "Howling Beast Aura",
    "울부짖는 짐승 오라"
  ],
  "狂派头饰": [
    "Decepticon Headband",
    "Decepticons 머리띠"
  ],
  "狂派手杖": [
    "Decepticon Cane",
    "디셉티콘즈 지팡이"
  ],
  "狂派气球": [
    "Decepticon Balloon",
    "디셉티콘 풍선"
  ],
  "狂派的猖獗": [
    "Rampage of the Decepticons",
    "디셉티콘의 난동"
  ],
  "狂热型方向盘": [
    "Fanatical Steering Wheel",
    "광적인 스티어링 휠"
  ],
  "狂蟒战士": [
    "Anaconda Warrior",
    "아나콘다 전사"
  ],
  "狂野战车SR": [
    "Wild Tank SR",
    "와일드 탱크 SR"
  ],
  "狂风 Z7+": [
    "Wind Z7+",
    "윈드 Z7+"
  ],
  "狂风 Z7+红焰版": [
    "Fengfeng Z7+Red Flame Edition",
    "Fengfeng Z7+Red Flame 에디션"
  ],
  "狂风Z7+无限券": [
    "Wind Z7+ Unlimited Coupon",
    "Wind Z7+ 무제한 쿠폰"
  ],
  "狐獴头饰": [
    "Meerkat Headband",
    "미어캣 머리띠"
  ],
  "狐獴气球": [
    "Meerkat Balloon",
    "미어캣 풍선"
  ],
  "狗狗小乖": [
    "Dog Uni",
    "개우니"
  ],
  "狗骨头气球": [
    "Dog Bone Balloon",
    "개뼈 풍선"
  ],
  "狩猎气球": [
    "Hunting Balloon",
    "헌팅 풍선"
  ],
  "独眼包扎护目镜": [
    "One-eyed Goggles",
    "한쪽 눈 붕대 고글"
  ],
  "独眼怪护目镜": [
    "Cyclops Goggles",
    "외눈박이 괴물 고글"
  ],
  "独眼里昂": [
    "One-eyed Leon",
    "애꾸눈 레온"
  ],
  "独角兽 HT+": [
    "Unicorn HT+",
    "유니콘 HT+"
  ],
  "独角兽手杖": [
    "Unicorn Cane",
    "유니콘 지팡이"
  ],
  "独角兽泳圈 V1": [
    "Unicorn swimming ring V1",
    "유니콘 수영 반지 V1"
  ],
  "独角兽睡衣奈尔": [
    "Unicorn Pajamas Nair",
    "유니콘 파자마나이르"
  ],
  "独角兽睡衣奈尔气球": [
    "Unicorn Pajamas Nair Balloon",
    "유니콘 파자마나이르 풍선"
  ],
  "独角兽礼盒": [
    "Unicorn Gift Box",
    "유니콘 선물 상자"
  ],
  "狮子座气球": [
    "Leo Balloon",
    "레오 풍선"
  ],
  "狮子座雯雯": [
    "Leo Wenwen",
    "레오원원"
  ],
  "狮子座雯雯气球": [
    "Leo Wenwen Balloon",
    "레오원원 풍선"
  ],
  "狮王手杖": [
    "Lion King Cane",
    "라이온킹 지팡이"
  ],
  "狮王气球": [
    "Lion Balloon",
    "라이온킹 풍선"
  ],
  "狮王车PRO": [
    "Lion Car PRO",
    "라이온카 PRO"
  ],
  "狮王车SR": [
    "Lion Car SR",
    "라이온카 SR"
  ],
  "狮王车SR无限券": [
    "Lion Car SR Unlimited Coupon",
    "라이온카 SR 무제한 쿠폰"
  ],
  "狮王车SR气球": [
    "Lion Car SR Balloon",
    "라이온카 SR 풍선"
  ],
  "狮王车牌": [
    "Lion license plate",
    "라이온 번호판"
  ],
  "狼牙棒头饰": [
    "Mace Headband",
    "철퇴 머리띠"
  ],
  "猎影敞篷跑车": [
    "Hunter Roadster",
    "헌터 로드스터"
  ],
  "猎影敞篷跑车 GT": [
    "Shadow Convertible GT",
    "섀도 컨버터블 GT"
  ],
  "猎影敞篷跑车 GT卡片": [
    "Hunter Roadster GT Card",
    "헌터 로드스터 GT 카드"
  ],
  "猎影敞篷跑车卡片": [
    "Shadow Hunter Roadster Card",
    "섀도 헌터 로드스터 카드"
  ],
  "猎枪手杖": [
    "Shotgun Cane",
    "샷건 지팡이"
  ],
  "猎犬 HT": [
    "Hound HT",
    "하운드 HT"
  ],
  "猎犬 V1": [
    "Hound V1",
    "하운드 V1"
  ],
  "猎豹徽章气球": [
    "Cheetah Badge Balloon",
    "치타배지 풍선"
  ],
  "猎豹敞篷跑车": [
    "Cheetah Roadster",
    "치타 로드스터"
  ],
  "猎豹贴花": [
    "Cheetah Decal",
    "치타 데칼"
  ],
  "猎豹车牌": [
    "Cheetah license plate",
    "치타 번호판"
  ],
  "猎鹰 9": [
    "Falcon 9",
    "팔콘 9"
  ],
  "猎鹰 HT": [
    "Falcon HT",
    "팔콘 HT"
  ],
  "猎鹰 V1": [
    "Falcon V1",
    "팔콘 V1"
  ],
  "猎鹰PRO": [
    "Falcon PRO",
    "팔콘 PRO"
  ],
  "猎鹰SR": [
    "Falcon SR",
    "팔콘 SR"
  ],
  "猎鹰SR SE": [
    "Falcon SR SE",
    "팔콘 SR SE"
  ],
  "猕猴SR": [
    "Macaque SR",
    "마카크 SR"
  ],
  "猛禽 9": [
    "Raptor 9",
    "랩터 9"
  ],
  "猛禽 HT": [
    "Raptor HT",
    "랩터 HT"
  ],
  "猛禽 HT-S": [
    "Raptor HT-S",
    "랩터 HT-S"
  ],
  "猜拳礼盒": [
    "Janquan gift box",
    "Janquan 선물 상자"
  ],
  "猜拳箱": [
    "Pezzin Box",
    "페진 박스"
  ],
  "猩猩 V1": [
    "Orangutan V1",
    "오랑우탄 V1"
  ],
  "猩猩 V1卡片": [
    "Orangutan V1 Card",
    "오랑우탄 V1 카드"
  ],
  "猩猩 X": [
    "Orangutan X",
    "오랑우탄 X"
  ],
  "猩猩 Z7+": [
    "Gorilla Z7+",
    "고릴라 Z7+"
  ],
  "猫咪黑妞": [
    "Cat Dizni",
    "고양이디지니"
  ],
  "猫头鹰SR": [
    "Owl SR",
    "올빼미 SR"
  ],
  "猫头鹰头饰": [
    "Owl Headband",
    "올빼미 머리띠"
  ],
  "猫头鹰护目镜": [
    "Owl Goggles",
    "올빼미 고글"
  ],
  "猫头鹰车 PRO": [
    "Owl Car PRO",
    "올빼미 자동차 PRO"
  ],
  "猫脚印车牌": [
    "Cat footprint license plate",
    "고양이 발자국 번호판"
  ],
  "猴面宝石": [
    "Monkey Face Gem",
    "원숭이 얼굴 보석"
  ],
  "猴面气球": [
    "Monkey Face Balloon",
    "원숭이 얼굴 풍선"
  ],
  "玉兔 迅": [
    "Jade Rabbit XUN",
    "옥토끼 XUN"
  ],
  "玉兔SR": [
    "Yade Rabbit SR",
    "야드 래빗 SR"
  ],
  "玉子寿司气球": [
    "Tamako Sushi Balloon",
    "옥자 스시 풍선"
  ],
  "玉玺 X": [
    "Jade Seal X",
    "제이드씰X"
  ],
  "玉米串串手杖": [
    "Corn Skewers Cane",
    "옥수수 꼬치 지팡이"
  ],
  "玉米头饰": [
    "Corn Headband",
    "옥수수 머리띠"
  ],
  "玉米气球": [
    "Corn Balloon",
    "옥수수 풍선"
  ],
  "王冠头饰": [
    "Crown Headband",
    "크라운 머리띠"
  ],
  "王室宝藏": [
    "Royal Treasure",
    "왕실 보물"
  ],
  "王者之剑 X": [
    "King’s Sword X",
    "왕의 검 X"
  ],
  "玛特天秤头饰": [
    "Mart Libra Headband",
    "마트리브라 머리띠"
  ],
  "玩具士兵": [
    "Toy Soldier",
    "장난감 병사"
  ],
  "玩具士兵头饰": [
    "Toy Soldier Headband",
    "장난감 군인 머리띠"
  ],
  "玩具士兵气球": [
    "Toy Soldier Balloon",
    "장난감 군인 풍선"
  ],
  "玩具宝石": [
    "Toy Gem",
    "장난감 보석"
  ],
  "玩具宝箱头饰": [
    "Toy Treasure Chest Headband",
    "장난감 보물상자 머리띠"
  ],
  "玩具宝箱气球": [
    "Toy Treasure Box Balloon",
    "장난감 보물상자 풍선"
  ],
  "玩具木偶手杖": [
    "Toy Puppet Cane",
    "장난감 꼭두각시 지팡이"
  ],
  "玩具机器人-Z": [
    "Toy Robot-Z",
    "장난감 로봇-Z"
  ],
  "玩具机器人-Z无限券": [
    "Toy Robot-Z Unlimited Coupon",
    "토이로봇Z 무제한 쿠폰"
  ],
  "玩具鸭气球": [
    "Toy Duck Balloon",
    "장난감오리 풍선"
  ],
  "玫瑰糖果气球": [
    "Rose Candy Balloon",
    "로즈캔디 풍선"
  ],
  "玫瑰车牌": [
    "Rose License Plate",
    "로즈 번호판"
  ],
  "环游世界宝石": [
    "Around the World Gems",
    "전 세계 보석"
  ],
  "环游世界小屋": [
    "Around the World Cabin",
    "어라운드 더 월드 캐빈"
  ],
  "环游世界金卡": [
    "Around the World Gold Card",
    "전 세계 골드 카드"
  ],
  "环游世界铜卡": [
    "Around the World Bronze Card",
    "세계일주 브론즈 카드"
  ],
  "环游世界银卡": [
    "Around the World Silver Card",
    "세계일주 실버카드"
  ],
  "玲珑天使 Z7": [
    "Exquisite Angel Z7",
    "절묘한 엔젤 Z7"
  ],
  "珊瑚头饰": [
    "Coral Headband",
    "산호 머리띠"
  ],
  "珍爱气球": [
    "Cherish Balloon",
    "풍선을 소중히"
  ],
  "珍爱炫光": [
    "Cherish Aura",
    "체리쉬 오라"
  ],
  "珍珠贝壳气球": [
    "Pearl Shell Balloon",
    "진주조개 풍선"
  ],
  "球棒手杖": [
    "Bat Cane",
    "야구 방망이 지팡이"
  ],
  "球门 X": [
    "Goal X",
    "골 X"
  ],
  "球门头饰": [
    "Goal Headband",
    "축구 골대 머리띠"
  ],
  "琉璃 Z7+": [
    "Liu Li Z7+",
    "리우 리 Z7+"
  ],
  "琉璃Z7+无限券": [
    "Liuli Z7+ unlimited coupons",
    "Liuli Z7+ 무제한 쿠폰"
  ],
  "璀璨烟花": [
    "Bright fireworks",
    "밝은 불꽃놀이"
  ],
  "瓜子（三国版）": [
    "Melon seeds (Three Kingdoms version)",
    "멜론씨앗(삼국지버전)"
  ],
  "瓜子（秦汉版）": [
    "Melon seeds (Qin and Han edition)",
    "멜론씨앗(진한편)"
  ],
  "瓶装矿泉水": [
    "Bottled mineral water",
    "생수병"
  ],
  "瓶装矿泉水头饰": [
    "Bottled Mineral Water Headband",
    "생수 머리띠"
  ],
  "甘肃888车牌": [
    "Gansu 888 license plate",
    "간쑤 888 번호판"
  ],
  "甜心护目镜": [
    "Sweetheart Goggles",
    "Sweetheart 고글"
  ],
  "甜橙气球": [
    "Sweet Orange Balloon",
    "스위트오렌지 풍선"
  ],
  "甜甜圈包装线": [
    "Donut Packaging Line",
    "도넛 포장라인"
  ],
  "甜甜圈快餐车 X": [
    "Donut Food Truck X",
    "도넛 푸드트럭 X"
  ],
  "甜糯南瓜气球": [
    "Sweet Glutinous Pumpkin Balloon",
    "달콤한 찹쌀호박 풍선"
  ],
  "甜蛙气球": [
    "Sweet Frog Balloon",
    "달콤한 개구리 풍선"
  ],
  "甜蜜情侣车 Z7": [
    "Sweet couple car Z7",
    "달콤한 커플카 Z7"
  ],
  "甜蜜情侣车PRO": [
    "Sweet Couple Car PRO",
    "달콤한 커플카 PRO"
  ],
  "甜蜜情侣车SR": [
    "Sweet couple car SR",
    "달콤한 커플카 SR"
  ],
  "甜蜜棒棒糖": [
    "Sweet Lollipop",
    "달콤한 롤리팝"
  ],
  "甜蜜的橙色糖果": [
    "Sweet Orange Candy",
    "달콤한 오렌지 캔디"
  ],
  "甜蜜的糖果盒": [
    "Sweet Candy Box",
    "달콤한 사탕 상자"
  ],
  "甜蜜的紫色糖果": [
    "Sweet Purple Candy",
    "달콤한 보라색 사탕"
  ],
  "甜蜜的红色糖果": [
    "Sweet Red Candy",
    "달콤한 빨간 사탕"
  ],
  "甜蜜的绿色糖果": [
    "Sweet Green Candy",
    "달콤한 녹색 사탕"
  ],
  "甜蜜的蓝色糖果": [
    "Sweet Blue Candy",
    "달콤한 파란색 캔디"
  ],
  "甜蜜的青色糖果": [
    "Sweet teal candy",
    "달콤한 청록색 캔디"
  ],
  "甜蜜的黄色糖果": [
    "Sweet Yellow Candy",
    "달콤한 노란색 사탕"
  ],
  "甜蜜粉色喷漆": [
    "Sweet Pink Paint",
    "스위트 핑크 페인트"
  ],
  "甜蜜粉色染色剂": [
    "Sweet Pink Dye",
    "스위트 핑크 염색약"
  ],
  "甜蜜茶杯 V1": [
    "Sweet Tea Cup V1",
    "스윗티컵 V1"
  ],
  "甜蜜草莓 9": [
    "Sweet Strawberry 9",
    "달콤한 딸기 9"
  ],
  "甜蜜草莓礼盒": [
    "Sweet Strawberry Gift Box",
    "달콤한 딸기 선물 상자"
  ],
  "甜蜜马卡龙头饰": [
    "Sweet Macaron Headband",
    "달콤한 마카롱 머리띠"
  ],
  "甜豆浆": [
    "Sweet soy milk",
    "달콤한 두유"
  ],
  "生日蜡烛": [
    "Birthday Candle",
    "생일 촛불"
  ],
  "甲骨文炫光": [
    "Oracle Aura",
    "오라클 오라"
  ],
  "申公豹": [
    "Shen Gongbao",
    "신공표"
  ],
  "申公豹气球": [
    "Shen Gongbao Balloon",
    "신공표 풍선"
  ],
  "电光 X": [
    "Lightning X",
    "전광 X"
  ],
  "电光印迹": [
    "Electric Skid Mark",
    "전광 스키드 마크"
  ],
  "电光翅膀": [
    "Electric Wings",
    "전기 날개"
  ],
  "电子换人牌手杖": [
    "Electronic substitution card Cane",
    "전자대체카드 지팡이"
  ],
  "电池": [
    "Battery",
    "배터리"
  ],
  "电池头饰": [
    "Battery Headband",
    "배터리 머리띠"
  ],
  "电磁王SR": [
    "Electromagnetic King SR",
    "전자기왕 SR"
  ],
  "电磁脉冲炫光": [
    "Electromagnetic Pulse Aura",
    "전자기 펄스 오라"
  ],
  "电锯 X": [
    "Chainsaw X",
    "전기톱 X"
  ],
  "电锯头饰": [
    "Chainsaw Headband",
    "전기톱 머리띠"
  ],
  "电音 V1": [
    "Electronic Music V1",
    "전자 음악 V1"
  ],
  "电音 V1卡片": [
    "Electronic Music V1 Card",
    "전자 음악 V1 카드"
  ],
  "电音 X": [
    "Electronic Music X",
    "전자음악 X"
  ],
  "电音 迅": [
    "Electronic Music XUN",
    "전자음악 XUN"
  ],
  "画笔手杖": [
    "Brush Cane",
    "붓 지팡이"
  ],
  "略有成就气球": [
    "Slightly Achieved Balloon",
    "약간의 성취 풍선"
  ],
  "番茄气球": [
    "Tomato Balloon",
    "토마토 풍선"
  ],
  "疯狂老爷车 R4": [
    "Crazy classic car R4",
    "미친 클래식 자동차 R4"
  ],
  "疾影 9": [
    "Shiying 9",
    "시잉 9"
  ],
  "疾影 9（网吧）": [
    "Shiying 9 (Internet Cafe)",
    "시잉 9 (인터넷 카페)"
  ],
  "疾影 Z7": [
    "Shiying Z7",
    "시잉 Z7"
  ],
  "疾影 Z7引擎": [
    "Shiying Z7 engine",
    "시잉 Z7 엔진"
  ],
  "疾影 Z7车体": [
    "Shiying Z7 body",
    "시잉 Z7 본체"
  ],
  "疾影 Z7车灯": [
    "Jiying Z7 car light",
    "지잉 Z7 자동차 조명"
  ],
  "疾影 Z7轮胎": [
    "Shiying Z7 tires",
    "시잉 Z7 타이어"
  ],
  "疾影 迅": [
    "Shiying XUN",
    "쉬잉 XUN"
  ],
  "疾影SR": [
    "Shiying SR",
    "시잉 SR"
  ],
  "疾影幸运宝石": [
    "Quick Shadow Lucky Gem",
    "퀵 섀도우 럭키 젬"
  ],
  "疾影幸运宝石气球": [
    "Fast Shadow Lucky Gem Balloon",
    "시잉 럭키젬 풍선"
  ],
  "疾苍 迅": [
    "Ji Cang XUN",
    "지창 XUN"
  ],
  "疾走黑骑士 HT+": [
    "Racing Black Knight HT+",
    "질주 흑기사 HT+"
  ],
  "疾走黑骑士HT+引擎": [
    "Knight HT+ engine",
    "스위프트 블랙 기사HT+ 엔진"
  ],
  "疾走黑骑士HT+无限券": [
    "Quick Black Knight HT+ Unlimited Coupon",
    "퀵블랙기사HT+무제한쿠폰"
  ],
  "疾走黑骑士HT+车体": [
    "Speed black Knight HT+ body",
    "스피드 블랙 기사HT+ 바디"
  ],
  "疾走黑骑士HT+车灯": [
    "Speed black Knight HT+ headlights",
    "스피드 블랙 기사HT+ 자동차 조명"
  ],
  "疾走黑骑士HT+轮胎": [
    "Speed black Knight HT+ tires",
    "스피드 블랙기사HT+ 타이어"
  ],
  "疾速敞篷跑车": [
    "Fast Roadster",
    "빠른 로드스터"
  ],
  "疾速敞篷跑车喷漆": [
    "Fast Roadster Paint",
    "빠른 로드스터 도색"
  ],
  "疾速敞篷跑车手杖": [
    "Fast Roadster Cane",
    "스피드 로드스터 지팡이"
  ],
  "疾速敞篷跑车染色剂": [
    "Fast Roadster Dye",
    "스피드 로드스터 염색약"
  ],
  "疾速敞篷跑车气球": [
    "Balloon, a fast roadster",
    "빠른 로드스터 풍선"
  ],
  "疾速敞篷跑车箱": [
    "Speed Cabriolet Box",
    "스피드 카브리올레 박스"
  ],
  "疾风 9": [
    "Blast 9",
    "폭발 9"
  ],
  "疾风 PRO": [
    "Blast PRO",
    "폭발 PRO"
  ],
  "疾风 R4": [
    "Half Wind R4",
    "반풍 R4"
  ],
  "疾风 Z7": [
    "Haifeng Z7",
    "하이펑 Z7"
  ],
  "疾风 Z7+ W": [
    "Half Wind Z7+ W",
    "반풍 Z7+ W"
  ],
  "疾风SR": [
    "Hayfeng SR",
    "하이펑 SR"
  ],
  "疾风Z7无限券": [
    "Halfwind Z7 unlimited coupons",
    "Halfwind Z7 무제한 쿠폰"
  ],
  "疾风车牌": [
    "Haifeng license plate",
    "하이펑 번호판"
  ],
  "痞子虎": [
    "Ruffian Tiger",
    "루피안 타이거"
  ],
  "白天使翅膀头饰": [
    "White Angel Wings Headband",
    "하얀 천사날개 머리띠"
  ],
  "白手套车牌": [
    "White Glove License Plate",
    "백장갑 번호판"
  ],
  "白旗手杖": [
    "White Flag Cane",
    "백기 지팡이"
  ],
  "白水晶苹果": [
    "White Crystal Apple",
    "화이트 크리스탈 사과"
  ],
  "白牛 X": [
    "White Bull X",
    "흰 소 X"
  ],
  "白牛 X Test": [
    "White Bull X Test",
    "화이트불 X 테스트"
  ],
  "白牛 X卡片": [
    "White Bull X Card",
    "화이트불 X 카드"
  ],
  "白素贞": [
    "Bai Suzhen",
    "바이쑤전"
  ],
  "白素贞气球": [
    "Bai Suzhen Balloon",
    "백소정 풍선"
  ],
  "白羊座气球": [
    "Aries Balloon",
    "양자리 풍선"
  ],
  "白羊座黑妞": [
    "Aries Dizni",
    "양자리디지니"
  ],
  "白羊座黑妞气球": [
    "Aries Dizni Balloon",
    "Aries디지니 풍선"
  ],
  "白色传感器": [
    "White Sensor",
    "흰색 센서"
  ],
  "白色加速器": [
    "White Accelerator",
    "화이트 액셀러레이터"
  ],
  "白色加速部件": [
    "White Acceleration Parts",
    "화이트 가속 부품"
  ],
  "白色升级箱": [
    "White Upgrade Box",
    "화이트 업그레이드 상자"
  ],
  "白色变速箱": [
    "White gearbox",
    "흰색 기어박스"
  ],
  "白色喷漆": [
    "White Paint",
    "화이트 페인트"
  ],
  "白色安全轮胎": [
    "White safety tires",
    "흰색 안전 타이어"
  ],
  "白色宝宝": [
    "White Bazzi",
    "화이트배찌"
  ],
  "白色尾灯": [
    "White tail light",
    "흰색 후미등"
  ],
  "白色幻影 HT+ C": [
    "White Phantom HT+ C",
    "화이트 팬텀 HT+ C"
  ],
  "白色幻影 HT+ H": [
    "White Phantom HT+ H",
    "화이트 팬텀 HT+ H"
  ],
  "白色染色剂": [
    "White Dye",
    "백색 염색약"
  ],
  "白色油泵": [
    "White Oil Pump",
    "화이트 오일 펌프"
  ],
  "白色羽毛": [
    "White Feather",
    "하얀 깃털"
  ],
  "白色聚能环": [
    "White energy-gathering ring",
    "하얀 에너지 수집 반지"
  ],
  "白色越野轮胎": [
    "White Off-Road Tires",
    "흰색 오프로드 타이어"
  ],
  "白色钢琴 HT+": [
    "White Piano HT+",
    "화이트 피아노 HT+"
  ],
  "白虎 HT+": [
    "White Tiger HT+",
    "백호 HT+"
  ],
  "白虎 HT-R": [
    "White Tiger HT-R",
    "백호 HT-R"
  ],
  "白金神秘尾翼": [
    "Platinum Mysterious Spoiler",
    "플래티넘 미스터리 스포일러"
  ],
  "白银像素礼盒": [
    "Silver Pixel Gift Box",
    "실버 픽셀 선물 상자"
  ],
  "白银威龙 迅": [
    "Silver Dragon XUN",
    "실버 드래곤 XUN"
  ],
  "白银礼物盒": [
    "Silver gift box",
    "은색 선물 상자"
  ],
  "白银齿轮": [
    "Silver Gear",
    "실버 기어"
  ],
  "白银齿轮VIP": [
    "Silver Gear VIP",
    "실버기어 VIP"
  ],
  "白银齿轮底座": [
    "Silver Gear Base",
    "실버 기어 베이스"
  ],
  "白银齿轮底座VIP": [
    "Silver Gear Base VIP",
    "실버기어 베이스 VIP"
  ],
  "白雪人": [
    "Yeti",
    "예티"
  ],
  "白雪人气球": [
    "Yeti Balloon",
    "예티 풍선"
  ],
  "白马SR": [
    "White Horse SR",
    "백마 SR"
  ],
  "白马气球": [
    "White Horse Balloon",
    "백백 풍선"
  ],
  "白鲸 X": [
    "Beluga X",
    "벨루가 X"
  ],
  "白鼠宝石": [
    "White Rat Gem",
    "흰쥐 보석"
  ],
  "白鼠查理": [
    "Charlie the White Rat",
    "흰쥐 찰리"
  ],
  "白龙 Z7+": [
    "White Dragon Z7+",
    "화이트 드래곤 Z7+"
  ],
  "白龙Z7+升级券": [
    "White Dragon Z7+ Upgrade Coupon",
    "화이트 드래곤 Z7+ 업그레이드 쿠폰"
  ],
  "白龙Z7+无限券": [
    "White Dragon Z7+ Unlimited Coupon",
    "화이트 드래곤 Z7+ 무제한 쿠폰"
  ],
  "百叶窗护目镜": [
    "Louvre Goggles",
    "루브르 고글"
  ],
  "百合车牌": [
    "Lily license plate",
    "릴리 번호판"
  ],
  "百里马气球": [
    "Ballima Balloon",
    "바리마 풍선"
  ],
  "皇冠宝石": [
    "Crown Jewel",
    "왕관보석"
  ],
  "皇冠敞篷跑车": [
    "Crown Roadster",
    "크라운 로드스터"
  ],
  "皇冠敞篷跑车气球": [
    "Crown Cabriolet Balloon",
    "크라운 로드스터 풍선"
  ],
  "皇帝头饰": [
    "Emperor Headband",
    "황제 머리띠"
  ],
  "皮蛋": [
    "Dao",
    "다오"
  ],
  "皮蛋SR": [
    "Dao SR",
    "다오SR"
  ],
  "皮蛋专用车PRO": [
    "Dao Special Car PRO",
    "다오특수목적차량PRO"
  ],
  "皮蛋咕咕鸡装": [
    "Dao Gugu Chicken Costume",
    "다오구구치킨 의상"
  ],
  "皮蛋山雕装": [
    "Dao Vulture Outfit",
    "다오 독수리 의상"
  ],
  "皮蛋战斗气球": [
    "Dao Battle Balloon",
    "다오배틀 풍선"
  ],
  "皮蛋战斗车 迅": [
    "Dao Combat Vehicle XUN",
    "다오 전투차량 XUN"
  ],
  "皮蛋新年装": [
    "Dao New Year Outfit",
    "다오새해 의상"
  ],
  "皮蛋毁灭者SR": [
    "Dao Destroyer SR",
    "다오디스트로이어 SR"
  ],
  "皮蛋毁灭者SR升级包": [
    "Dao Destroyer SR Upgrade Pack",
    "다오 디스트로이어 SR 업그레이드 팩"
  ],
  "皮蛋气球": [
    "Dao Balloon",
    "다오 풍선"
  ],
  "皮蛋牛郎装": [
    "Dao cowherd outfit",
    "다오 소치기 옷"
  ],
  "皮蛋的幸运宝石": [
    "Dao’s Lucky Gem",
    "다오의 행운의 보석"
  ],
  "皮蛋的幸运宝石气球": [
    "Dao’s Lucky Gem Balloon",
    "다오의 행운 보석 풍선"
  ],
  "皮蛋的热情印章": [
    "Dao's Passion Seal",
    "다오의 열정 인장"
  ],
  "皮蛋的追忆怀旧魔盒": [
    "Dao's Nostalgic Magic Box",
    "다오의 추억 마법 상자"
  ],
  "皮蛋的雪花宝石": [
    "Dao Snowflake Gem",
    "다오의 눈송이 보석"
  ],
  "皮蛋的雪花气球": [
    "Dao’s Snowflake Balloon",
    "다오의 눈꽃 풍선"
  ],
  "皮蛋老虎装": [
    "Dao Tiger Outfit",
    "다오호랑이 의상"
  ],
  "皮蛋角色自选券": [
    "Dao Character Selection Voucher",
    "다오 캐릭터 선택권"
  ],
  "皮蛋计划 迅": [
    "Dao Project XUN",
    "다오 프로젝트 XUN"
  ],
  "皮蛋超人": [
    "Dao Superman",
    "다오슈퍼맨"
  ],
  "皮蛋超人卡片": [
    "Dao Superman Card",
    "다오슈퍼맨 카드"
  ],
  "皮蛋车牌": [
    "Dao license plate",
    "다오 번호판"
  ],
  "皮蛋追击者": [
    "Dao Chaser",
    "다오체이서"
  ],
  "皮蛋闰月箱": [
    "Dao leap month box",
    "다오 윤달 상자"
  ],
  "皮蛋震天雷必杀技": [
    "Dao Zhentian Lei’s special move",
    "다오천둥의 궁극기"
  ],
  "皮蛋骑士服饰": [
    "Dao Knight Clothing",
    "다오기사의류"
  ],
  "皮蛋鲫鱼饼装": [
    "Dao Fish-Shaped Pastry Outfit",
    "다오 붕어빵 의상"
  ],
  "皮质防风镜": [
    "Leather windshield",
    "가죽 앞유리"
  ],
  "皮革袋": [
    "Leather bag",
    "가죽 가방"
  ],
  "皮鞋盒": [
    "Leather shoe box",
    "가죽 신발 상자"
  ],
  "盾形罐头S01气球": [
    "Shield can S01 Balloon",
    "쉴드캔 S01 풍선"
  ],
  "眩晕炫光": [
    "Stun Aura",
    "현기증 오라"
  ],
  "睡眠头饰": [
    "Sleep Headband",
    "잠 머리띠"
  ],
  "睡眠眼罩护目镜": [
    "Sleep Eye Mask Goggles",
    "수면안대 고글"
  ],
  "睡衣雯雯": [
    "Pajamas Wenwen",
    "파자마원원"
  ],
  "短中分勇士": [
    "Center-Parted Warrior",
    "가르마 머리 용사"
  ],
  "石": [
    "Stone",
    "스톤"
  ],
  "石头头饰": [
    "Stone Headband",
    "돌 머리띠"
  ],
  "石头宝石": [
    "Stone Gem",
    "스톤 젬"
  ],
  "石头气球": [
    "Stone Balloon",
    "돌 풍선"
  ],
  "石头硬币": [
    "Stone Coin",
    "스톤 코인"
  ],
  "石斧手杖": [
    "Stone Ax Cane",
    "돌도끼 지팡이"
  ],
  "石磨 V1": [
    "Stone Mill V1",
    "스톤밀 V1"
  ],
  "石磨 V1卡片": [
    "Stone Mill V1 Card",
    "스톤 밀 V1 카드"
  ],
  "石精灵气球": [
    "Stone Elf Balloon",
    "돌요정 풍선"
  ],
  "石镐手杖": [
    "Stone Pickaxe Cane",
    "돌 괭이이 지팡이"
  ],
  "矿山主题气球": [
    "Mine Theme Balloon",
    "Mine 테마 풍선"
  ],
  "矿山奖牌": [
    "Mine Medal",
    "광산 메달"
  ],
  "矿工帽头饰": [
    "Miner Hat Headband",
    "광부 모자 머리띠"
  ],
  "矿泉水头饰": [
    "Mineral Water Headband",
    "생수 머리띠"
  ],
  "矿用人车 迅": [
    "Mining manned vehicle XUN",
    "채굴 유인 차량 XUN"
  ],
  "矿用人车 迅圣诞版": [
    "Mining Truck XUN Xmas Edition",
    "채굴 트럭 XUN 크리스마스 에디션"
  ],
  "砚台 X": [
    "Inkstone X",
    "벼루X"
  ],
  "破坏的舞狮宝石": [
    "Destroyed Lion Dance Gem",
    "파괴된 사자춤 보석"
  ],
  "破坏的舞狮车": [
    "Destroyed Lion Dance Car",
    "파괴된 사자춤 자동차"
  ],
  "破损葫芦瓶": [
    "Broken Gourd Bottle",
    "손상된조롱박 병"
  ],
  "破灭 X": [
    "Breaking X",
    "브레이킹X"
  ],
  "破碎的葱头眼镜": [
    "Broken Ethen Glasses",
    "깨진 에띠안경"
  ],
  "破裂海浪车手栏背景": [
    "Breaking Waves Rider Slot Background",
    "Breaking Waves라이더 흔들리는 배경"
  ],
  "硬币": [
    "Coin",
    "코인"
  ],
  "碳黑电音 V1": [
    "Carbon Black Electronic Music V1",
    "카본 블랙 전자 음악 V1"
  ],
  "磨杵作针宝石": [
    "Press and pestle to make needle gems",
    "압착하여 바늘 보석 만들기"
  ],
  "磨杵作针礼盒": [
    "Pestle and Needle Gift Box",
    "막대와 바늘 선물 상자"
  ],
  "祝福气球": [
    "Blessings Balloon",
    "축복 풍선"
  ],
  "神之国度小屋背景": [
    "God’s Kingdom Room Background",
    "God's Kingdom마이룸 배경"
  ],
  "神之国度气球": [
    "God’s Kingdom Balloon",
    "하나님의나라 풍선"
  ],
  "神之宝石": [
    "Gem of God",
    "신의 보석"
  ],
  "神兽-麒 V1": [
    "Mythical Beast-Qi V1",
    "Mythical Beast-Qi V1"
  ],
  "神兽-麟 V1": [
    "Mythical Beast-Lin V1",
    "신화수-린 V1"
  ],
  "神勇南瓜装": [
    "Brave Pumpkin Outfit",
    "용감한 호박 의상"
  ],
  "神奇太阳气球": [
    "Magical Sun Balloon",
    "마법의 태양 풍선"
  ],
  "神奇礼物盒": [
    "Magic Gift Box",
    "마법의 선물 상자"
  ],
  "神奇象宝宝宠物": [
    "Magic Baby Elephant Pet",
    "마법의 아기 코끼리 펫"
  ],
  "神奇魔方头饰": [
    "Magic Rubik’s Cube Headband",
    "마법의 루빅스 큐브 머리띠"
  ],
  "神殿之匙气球": [
    "Temple Key Balloon",
    "사원의 열쇠 풍선"
  ],
  "神灯头饰": [
    "Magic Lamp Headband",
    "Magic Lamp 머리띠"
  ],
  "神灯宝石": [
    "Magic Lamp Gem",
    "마법의 램프 보석"
  ],
  "神秘人S": [
    "Mysterious Man S",
    "수수께끼의 남자S"
  ],
  "神秘卡片": [
    "Mystery Card",
    "미스터리 카드"
  ],
  "神秘宝囊": [
    "Mysterious Treasure Bag",
    "신비한 보물가방"
  ],
  "神秘宝石": [
    "Mysterious Gem",
    "신비한 보석"
  ],
  "神秘工头": [
    "Mysterious Foreman",
    "수수께끼의 반장"
  ],
  "神秘工头劳动舞台宝箱": [
    "Mysterious Foreman Labor Stage Treasure Chest",
    "수수께끼의 반장 노동무대 보물상자"
  ],
  "神秘工头卡片": [
    "Mysterious Foreman Card",
    "수수께끼의 반장카드"
  ],
  "神秘工头幸运宝石": [
    "Mysterious Foreman Lucky Gem",
    "수수께끼의 반장 행운 보석"
  ],
  "神秘工头幸运气球": [
    "Mysterious Foreman Lucky Balloon",
    "수수께끼의 반장럭키 풍선"
  ],
  "神秘工头气球": [
    "Mysterious Foreman Balloon",
    "수수께끼의 반장 풍선"
  ],
  "神秘工头的幸运宝石": [
    "Mysterious Foreman’s Lucky Gem",
    "수수께끼의 반장의 행운의 보석"
  ],
  "神秘工头的幸运宝石气球": [
    "Mysterious Foreman’s Lucky Gem Balloon",
    "수수께끼의 반장의 행운의 보석 풍선"
  ],
  "神秘工头鲸鱼": [
    "Mysterious Foreman Whale",
    "수수께끼의 반장고래"
  ],
  "神秘工头鲸鱼装": [
    "Mysterious Foreman Whale Outfit",
    "수수께끼의 반장고래옷"
  ],
  "神秘幼苗": [
    "Mysterious Seedling",
    "신비로운 묘목"
  ],
  "神秘撞木": [
    "Mysterious wood collision",
    "신비로운 나무 충돌"
  ],
  "神秘熊猫 HT+": [
    "Mysterious Panda HT+",
    "신비의 판다 HT+"
  ],
  "神秘胶囊": [
    "Mystery Capsule",
    "미스터리 캡슐"
  ],
  "神秘能量": [
    "Mysterious Energy",
    "신비한 에너지"
  ],
  "神秘车辆": [
    "Mysterious Vehicle",
    "신비의 차량"
  ],
  "神秘钥匙": [
    "Mysterious Key",
    "신비한 열쇠"
  ],
  "神秘齿轮": [
    "Mysterious Gear",
    "신비한 기어"
  ],
  "神话的舞狮宝石": [
    "Mythical Lion Dance Gem",
    "신화적인 사자춤 보석"
  ],
  "神话的舞狮车": [
    "Mythical Lion Dance Car",
    "신화의 사자춤 자동차"
  ],
  "神龙护目镜": [
    "Divine Dragon Goggles",
    "신룡 고글"
  ],
  "神龙斗士": [
    "Dragon Fighter",
    "드래곤 파이터"
  ],
  "神龙石板": [
    "Dragon Slate",
    "드래곤 슬레이트"
  ],
  "神龙精魄": [
    "Shenlong Essence",
    "쉔롱 에센스"
  ],
  "祥瑞爆竹": [
    "Auspicious Firecrackers",
    "상서로운 폭죽"
  ],
  "祭祀长之杖": [
    "Staff of the Chief Priest",
    "대제사장의 지팡이"
  ],
  "祭祀长头饰": [
    "Chief Priest Headband",
    "대제사장 머리띠"
  ],
  "禁止停放气球": [
    "Parking of Balloon is prohibited",
    "주차 금지 풍선"
  ],
  "禁止加速气球": [
    "Disable acceleration Balloon",
    "가속금지 풍선"
  ],
  "禁止恋爱车牌": [
    "No love license plates",
    "사랑 번호판은 없습니다"
  ],
  "禁止撞击气球": [
    "Balloon collision prohibited",
    "영향 없음 풍선"
  ],
  "禁闭": [
    "Confinement",
    "감금"
  ],
  "禁闭尾翼": [
    "Confined rear wing",
    "제한된 리어 윙"
  ],
  "禁闭气球": [
    "Confinement Balloon",
    "감금 풍선"
  ],
  "福之礼弹": [
    "Blessing Gift Bullet",
    "축복선물탄"
  ],
  "福到车牌": [
    "Fu Dao license plate",
    "푸다오 번호판"
  ],
  "福尔摩斯": [
    "Holmes",
    "홈즈"
  ],
  "福尔摩斯气球": [
    "Holmes Balloon",
    "홈즈 풍선"
  ],
  "福建888车牌": [
    "Fujian 888 license plate",
    "푸젠 888 번호판"
  ],
  "福扇手杖": [
    "Fushan Cane",
    "복 부채 지팡이"
  ],
  "福星手杖": [
    "Lucky Star Cane",
    "럭키스타 지팡이"
  ],
  "福星爆竹": [
    "Fuxing Firecracker",
    "푸싱 폭죽"
  ],
  "福猪 V1": [
    "Lucky Pig V1",
    "행운의 돼지 V1"
  ],
  "福猪宝宝": [
    "Lucky Piglet",
    "복돼지 아기"
  ],
  "福猪迎祥车 R4": [
    "Lucky Pig Yingxiang Car R4",
    "행운의 돼지 잉샹 자동차 R4"
  ],
  "福福购物袋": [
    "Fufu Shopping Bag",
    "후푸 쇼핑백"
  ],
  "福福购物袋 2": [
    "Fufu Shopping Bag 2",
    "후푸 쇼핑백 2"
  ],
  "福袋": [
    "Lucky bag",
    "복주머니"
  ],
  "福袋气球": [
    "Lucky Bag Balloon",
    "럭키백 풍선"
  ],
  "离子 V1": [
    "Ion V1",
    "이온 V1"
  ],
  "离子 X": [
    "Ion X",
    "이온 X"
  ],
  "离子 迅": [
    "Ion XUN",
    "이온 XUN"
  ],
  "离子 迅 黑炎": [
    "Ion XUN Black Flame",
    "이온 XUN 블랙 플레임"
  ],
  "秋天的天空": [
    "Autumn sky",
    "가을하늘"
  ],
  "种子": [
    "Seed",
    "씨앗"
  ],
  "种子2阶段": [
    "Seed 2 stage",
    "시드 2단계"
  ],
  "种子3阶段": [
    "Seed 3 stage",
    "시드 3단계"
  ],
  "种子宝石": [
    "Seed Gem",
    "씨앗 보석"
  ],
  "秘密气球": [
    "Secret Balloon",
    "비밀 풍선"
  ],
  "积木头饰": [
    "Building Blocks Headband",
    "블록 머리띠"
  ],
  "积木宝石": [
    "Building Gem",
    "보석 쌓기"
  ],
  "积木气球": [
    "Building Block Balloon",
    "빌딩블록 풍선"
  ],
  "积木箱气球": [
    "Building Block Box Balloon",
    "빌딩박스 풍선"
  ],
  "积木运输车 迅": [
    "Building Block Transporter XUN",
    "빌딩 블록 운송업자 XUN"
  ],
  "移山神石": [
    "The Mountain-moving Stone",
    "산을 옮기는 돌"
  ],
  "稀有 X宝石": [
    "Rare X Gem",
    "레어 X 보석"
  ],
  "稀有补给箱": [
    "Rare Supply Box",
    "희귀 보급품 상자"
  ],
  "稀有车辆兑换券": [
    "Rare vehicle exchange coupon",
    "희귀차량 교환쿠폰"
  ],
  "稀有车辆礼盒": [
    "Rare vehicle gift box",
    "희귀 차량 선물 상자"
  ],
  "稀有部件 V1": [
    "Rare Parts V1",
    "희귀 부품 V1"
  ],
  "稀有部件 V1特殊箱": [
    "Rare Parts V1 Special Box",
    "희귀 부품 V1 스페셜 박스"
  ],
  "稀有部件 X": [
    "Rare Parts X",
    "희귀 부품 X"
  ],
  "稀有部件 迅特殊箱": [
    "Rare Parts XUN Special Box",
    "희귀 부품 XUN 스페셜 박스"
  ],
  "稻草人头饰": [
    "Scarecrow Headband",
    "허수아비 머리띠"
  ],
  "穆斯贝尔海姆箱": [
    "Muspelheim Box",
    "무스펠하임 상자"
  ],
  "空气宝箱": [
    "Air Treasure Chest",
    "공기 보물 상자"
  ],
  "空空卡": [
    "Empty card",
    "빈 카드"
  ],
  "突破角色盒": [
    "Breakthrough Character Box",
    "획기적 캐릭터 상자"
  ],
  "突袭 9": [
    "Raid 9",
    "레이드 9"
  ],
  "突袭 X": [
    "Raid X",
    "레이드 X"
  ],
  "竞争排位赛门票": [
    "Compete for qualifying tickets",
    "적격 티켓을 놓고 경쟁하세요"
  ],
  "竞争赛齿轮": [
    "Competition Gear",
    "대회 기어"
  ],
  "竞技场气球": [
    "Arena Balloon",
    "아레나 풍선"
  ],
  "竞技币": [
    "Sports Coin",
    "스포츠 코인"
  ],
  "竞速888 9": [
    "Racing 888 9",
    "레이싱 888 9"
  ],
  "竞速购物车 迅": [
    "Racing Cart XUN",
    "레이싱 카트 XUN"
  ],
  "竞速车幸运礼包": [
    "Racing Car Lucky Gift Pack",
    "레이싱카 행운의 선물 팩"
  ],
  "章鱼升级工具箱": [
    "Octopus Upgrade Toolbox",
    "Octopus 업그레이드 도구 상자"
  ],
  "章鱼气球": [
    "Octopus Balloon",
    "문어 풍선"
  ],
  "章鱼王": [
    "Octopus King",
    "문어왕"
  ],
  "章鱼王 9": [
    "Octopus King 9",
    "문어왕 9"
  ],
  "章鱼王SR": [
    "Octopus King SR",
    "문어왕 SR"
  ],
  "章鱼车": [
    "Octopus Car",
    "문어 자동차"
  ],
  "章鱼车 E2": [
    "Octopus Car E2",
    "문어자동차 E2"
  ],
  "章鱼车-R": [
    "Octopus Car-R",
    "문어자동차-R"
  ],
  "章鱼车PRO": [
    "Octopus Car PRO",
    "문어 자동차 PRO"
  ],
  "童话世界主题气球": [
    "Fairy World Theme Balloon",
    "요정의 세계 테마 풍선"
  ],
  "童话世界气球": [
    "Fairy Tale World Balloon",
    "동화세계 풍선"
  ],
  "童话驯鹿": [
    "Fairy Reindeer",
    "순록요정"
  ],
  "童话魔杖 X": [
    "Fairy Wand X",
    "요정 지팡이 X"
  ],
  "端午粽子气球": [
    "Dragon Boat Festival Zongzi Balloon",
    "용선축제 종즈 풍선"
  ],
  "端午节小屋背景": [
    "Dragon Boat Festival Room Background",
    "용선축제마이룸 배경"
  ],
  "端午节粽子头饰": [
    "Dragon Boat Festival Zongzi Headband",
    "단오절 쭝쯔 머리띠"
  ],
  "端午节粽子气球": [
    "Dragon Boat Festival Zongzi Balloon",
    "용선축제 종즈 풍선"
  ],
  "端午节龙舟": [
    "Dragon Boat Festival",
    "용선축제"
  ],
  "端午节龙舟气球": [
    "Dragon Boat Festival Balloon",
    "용선축제가 풍선으로 떠오릅니다"
  ],
  "竹子": [
    "Bamboo",
    "대나무"
  ],
  "竹子气球": [
    "Bamboo Balloon",
    "대나무 풍선"
  ],
  "竹宝捆": [
    "Bamboo Bundle",
    "대나무 묶음"
  ],
  "竹帽气球": [
    "Bamboo Hat Balloon",
    "대나무 모자 풍선"
  ],
  "竹片": [
    "Bamboo Chips",
    "대나무 칩"
  ],
  "竹片气球": [
    "Bamboo Balloon",
    "대나무칩 풍선"
  ],
  "竹笋": [
    "Bamboo Shoots",
    "대나무순"
  ],
  "竹笋宝石": [
    "Bamboo Shoot Gem",
    "대나무순 보석"
  ],
  "竹筒宝石": [
    "Bamboo Tube Gemstone",
    "대나무 관 원석"
  ],
  "笑-表情气球": [
    "Laugh-Emoji Balloon",
    "웃음-이모티콘 풍선"
  ],
  "笑笑头饰": [
    "Xiaoxiao Headband",
    "미소 머리띠"
  ],
  "笑脸宝石": [
    "Smiley Face Gem",
    "웃는 얼굴 보석"
  ],
  "笑脸护目镜": [
    "Smiley Goggles",
    "웃는 얼굴 고글"
  ],
  "笑脸猫": [
    "Smiley cat",
    "웃는 고양이"
  ],
  "笑脸苗苗头饰": [
    "Smiley Face Miaomiao Headband",
    "Smiley Miaomiao 머리띠"
  ],
  "笑脸苗苗手杖": [
    "Smiley Miaomiao Cane",
    "웃는 얼굴 먀오먀오 지팡이"
  ],
  "笑脸苗苗气球": [
    "Smiley Miaomiao Balloon",
    "웃는 얼굴 먀오먀오 풍선"
  ],
  "笔记本头饰": [
    "Laptop Headband",
    "노트 머리띠"
  ],
  "笔记本气球": [
    "Notebook Balloon",
    "노트북 풍선"
  ],
  "符咒头饰": [
    "Spell Headband",
    "Spell 머리띠"
  ],
  "符咒封印箱": [
    "Spell Sealing Box",
    "주문 봉인 상자"
  ],
  "符咒护目镜": [
    "Spell Goggles",
    "주문 고글"
  ],
  "符咒车牌": [
    "Charm License Plate",
    "참 번호판"
  ],
  "第5章特殊通行证箱": [
    "Chapter 5 Special Pass Box",
    "5장 스페셜 패스 박스"
  ],
  "第6章特殊通行证箱": [
    "Chapter 6 Special Pass Box",
    "6장 스페셜 패스 박스"
  ],
  "笼罩的阴影主题气球": [
    "Shrouded Shadow Theme Balloon",
    "Shrouded Shadow 테마 풍선"
  ],
  "等离子 9 EXT": [
    "Plasma 9 EXT",
    "플라즈마 9 EXT"
  ],
  "等离子 9 FT": [
    "Plasma 9 FT",
    "플라즈마 9 FT"
  ],
  "等离子 9 PT": [
    "Plasma 9 PT",
    "플라즈마 9PT"
  ],
  "等离子 FT": [
    "Plasma FT",
    "플라즈마FT"
  ],
  "等离子 FT-R": [
    "Plasma FT-R",
    "플라즈마 FT-R"
  ],
  "等离子 FXT": [
    "Plasma FXT",
    "플라즈마 FXT"
  ],
  "等离子 HT+": [
    "Plasma HT+",
    "플라즈마 HT+"
  ],
  "等离子 HT+X": [
    "Plasma HT+X",
    "플라즈마 HT+X"
  ],
  "等离子 HTEV": [
    "Plasma HTEV",
    "플라즈마 HTEV"
  ],
  "等离子 HTF": [
    "Plasma HTF",
    "플라즈마 HTF"
  ],
  "等离子 HTP": [
    "Plasma HTP",
    "플라즈마 HTP"
  ],
  "等离子 K7无限券": [
    "Plasma K7 Unlimited Coupon",
    "플라즈마 K7 무제한 쿠폰"
  ],
  "等离子 K7精简版": [
    "Plasma K7 Lite",
    "플라즈마 K7 라이트"
  ],
  "等离子 K7黄金版": [
    "Plasma K7 Gold Edition",
    "플라즈마 K7 골드 에디션"
  ],
  "等离子 PT": [
    "Plasma PT",
    "플라즈마PT"
  ],
  "等离子 V1": [
    "Plasma V1",
    "플라즈마 V1"
  ],
  "等离子 V1卡片": [
    "Plasma V1 Card",
    "플라즈마 V1 카드"
  ],
  "等离子 X EXT": [
    "Plasma X EXT",
    "플라즈마 X EXT"
  ],
  "等离子 X FT": [
    "Plasma X FT",
    "플라즈마 X FT"
  ],
  "等离子 X PT": [
    "Plasma X PT",
    "플라즈마 X PT"
  ],
  "等离子 X头饰": [
    "Plasma X Headband",
    "플라즈마 X 머리띠"
  ],
  "等离子 X气球": [
    "Plasma X Balloon",
    "플라즈마 X 풍선"
  ],
  "等离子 Z7+": [
    "Plasma Z7+",
    "플라즈마 Z7+"
  ],
  "等离子 迅": [
    "Plasma XUN",
    "플라즈마 XUN"
  ],
  "等离子 迅气球": [
    "Plasma XUN Balloon",
    "플라즈마 XUN 풍선"
  ],
  "等离子 迅箱": [
    "Plasma XUN Box",
    "플라즈마 XUN 상자"
  ],
  "等离子EXT": [
    "Plasma EXT",
    "플라즈마 EXT"
  ],
  "等离子EXT-W型": [
    "Plasma EXT-W type",
    "플라즈마 EXT-W형"
  ],
  "等离子EXT纪念气球": [
    "Plasma EXT Commemorative Balloon",
    "플라즈마 EXT 메모리얼 풍선"
  ],
  "等离子EXT纪念部件": [
    "Plasma EXT Commemorative Parts",
    "플라즈마 EXT 기념파츠"
  ],
  "等离子EXT车牌": [
    "Plasma EXT license plate",
    "플라즈마 EXT 번호판"
  ],
  "等离子EXT黄金版": [
    "Plasma EXT Gold Edition",
    "플라즈마 EXT 골드 에디션"
  ],
  "等离子HTEV无限券": [
    "Plasma HTEV Unlimited Coupon",
    "플라즈마 HTEV 무제한 쿠폰"
  ],
  "等离子M宝石": [
    "Plasma M Gem",
    "플라즈마M젬"
  ],
  "等离子PXT": [
    "Plasma PXT",
    "플라즈마 PXT"
  ],
  "等离子SR": [
    "Plasma SR",
    "플라즈마 SR"
  ],
  "等离子Z7+无限券": [
    "Plasma Z7+ Unlimited Coupon",
    "플라즈마 Z7+ 무제한 쿠폰"
  ],
  "等离子印迹": [
    "Plasma Skid Mark",
    "플라즈마스키드 마크"
  ],
  "等离子护目镜": [
    "Plasma Goggles",
    "플라즈마 고글"
  ],
  "等级赛奖杯": [
    "Grade Tournament Trophy",
    "등급 토너먼트 트로피"
  ],
  "等级赛排名奖杯": [
    "Level Competition Ranking Trophy",
    "레벨 경쟁 순위 트로피"
  ],
  "等级赛竞速盒": [
    "Level Race Racing Box",
    "레벨 레이스 레이싱 박스"
  ],
  "等级赛道具盒": [
    "Ranked Match Item Box",
    "랭킹 매치 아이템 상자"
  ],
  "筋斗云 9": [
    "Somersault Cloud 9",
    "서머솔트 클라우드 9"
  ],
  "筋斗云SR": [
    "Somersault Cloud SR",
    "서머솔트 클라우드 SR"
  ],
  "签到簿": [
    "Sign-in book",
    "로그인 북"
  ],
  "签到金币": [
    "Sign in Lucci",
    "로그인 루찌"
  ],
  "签到金币Ⅱ": [
    "Sign in LucciⅡ",
    "로그인 루찌II"
  ],
  "篮球头饰": [
    "Basketball Headband",
    "농구 머리띠"
  ],
  "篮球气球": [
    "Basketball Balloon",
    "농구 풍선"
  ],
  "米德加尔特箱": [
    "Midgard Chest",
    "미드가드 체스트"
  ],
  "米田共": [
    "Yoneda Ko",
    "요네다 고"
  ],
  "米田共勺": [
    "Yoneda shared a spoon",
    "요네다가 숟가락을 나눴어요"
  ],
  "米田共头饰": [
    "Yoneda Headband",
    "요네다 쿄 머리띠"
  ],
  "米田共手棒": [
    "Yoneda’s hand stick",
    "요네다의 손봉"
  ],
  "米田共气球": [
    "Yoneda Ko Balloon",
    "요네다코 풍선"
  ],
  "米田共的惊喜": [
    "Yoneda’s surprise",
    "요네다의 서프라이즈"
  ],
  "粉兔 V1": [
    "Pink Rabbit V1",
    "핑크 래빗 V1"
  ],
  "粉兔面具护目镜": [
    "Pink Rabbit Mask Goggles",
    "분홍토끼 마스크 고글"
  ],
  "粉红企鹅": [
    "Pink Penguin",
    "핑크 펭귄"
  ],
  "粉红猫爪头饰": [
    "Pink Cat Claw Headband",
    "Pink Cat Claw 머리띠"
  ],
  "粉红猫爪气球": [
    "Pink Cat Claw Balloon",
    "분홍 고양이 발톱 풍선"
  ],
  "粉红糖果气球": [
    "Pink Candy Balloon",
    "핑크캔디 풍선"
  ],
  "粉红色心型气球": [
    "Pink Heart Balloon",
    "핑크 하트 모양의 풍선"
  ],
  "粉红蛇 HT": [
    "Pink Snake HT",
    "핑크 스네이크 HT"
  ],
  "粉红蝴蝶结眼镜": [
    "Pink bow glasses",
    "분홍 리본 안경"
  ],
  "粉红马拉松 迅": [
    "Pink Marathon XUN",
    "핑크마라톤 XUN"
  ],
  "粉红马拉松 迅气球": [
    "Pink Marathon XUN Balloon",
    "핑크마라톤 XUN 풍선"
  ],
  "粉红齿轮": [
    "Pink Gear",
    "핑크 기어"
  ],
  "粉色VR护目镜": [
    "Pink VR Goggles",
    "핑크 VR 고글"
  ],
  "粉色像素翅膀炫光": [
    "Pink Pixel Wings Aura",
    "핑크 픽셀 날개 오라"
  ],
  "粉色兔子气球": [
    "Pink Rabbit Balloon",
    "분홍토끼 풍선"
  ],
  "粉色兔耳头饰": [
    "Pink Rabbit Ears Headband",
    "핑크 토끼 귀"
  ],
  "粉色升级礼盒": [
    "Pink upgrade gift box",
    "핑크색 업그레이드 선물 상자"
  ],
  "粉色喷漆": [
    "Pink Paint",
    "핑크 페인트"
  ],
  "粉色小福猪": [
    "Pink Little Lucky Pig",
    "핑크빛 작은 행운돼지"
  ],
  "粉色控制器手杖": [
    "Pink Controller Cane",
    "핑크 컨트롤러 지팡이"
  ],
  "粉色染色剂": [
    "Pink Dye",
    "핑크 염색약"
  ],
  "粉色浪漫小屋背景": [
    "Pink Romantic Room Background",
    "핑크 로맨틱 마이룸 배경"
  ],
  "粉色浪漫礼盒": [
    "Pink Romantic Gift Box",
    "핑크 로맨틱 선물 상자"
  ],
  "粉色海盗船长": [
    "Pink Captain Lodumani",
    "핑크 로두마니 선장"
  ],
  "粉色爱心炫光": [
    "Pink Love Aura",
    "핑크 하트 오라"
  ],
  "粉色积木护目镜": [
    "Pink Building Block Goggles",
    "핑크색 빌딩블록 고글"
  ],
  "粉色章鱼": [
    "Pink Octopus",
    "분홍문어"
  ],
  "粉色米田共头饰": [
    "Pink Yoneda Headband",
    "분홍 똥 머리띠"
  ],
  "粉色翅膀": [
    "Pink Wings",
    "핑크 날개"
  ],
  "粉色蝴蝶翅膀": [
    "Pink Butterfly Wings",
    "분홍 나비 날개"
  ],
  "粉色行李箱": [
    "Pink suitcase",
    "분홍색 여행가방"
  ],
  "粉色车手名喷漆": [
    "Pink rider name Paint",
    "핑크 라이더 이름 페인트"
  ],
  "粉色郁金香气球": [
    "Pink Tulip Balloon",
    "핑크 튤립 풍선"
  ],
  "粉色顽皮熊": [
    "Pink Naughty Bear",
    "분홍 장난꾸러기 곰"
  ],
  "粉色饼干 9": [
    "Pink Cookie 9",
    "핑크 쿠키 9"
  ],
  "粉色骑行护目镜": [
    "Pink Riding Goggles",
    "핑크라이드 고글"
  ],
  "粒子激活器(not used)": [
    "Particle Activator(not used)",
    "파티클 액티베이터(사용되지 않음)"
  ],
  "粒子激活器Black": [
    "Particle Activator Black",
    "파티클 활성제 블랙"
  ],
  "粒子激活器R": [
    "Particle Activator R",
    "입자 활성화기 R"
  ],
  "粒子激活器S": [
    "Particle Activator S",
    "입자 활성기 S"
  ],
  "粒子激活器W": [
    "Particle Activator W",
    "입자 활성기 W"
  ],
  "粽叶宝石": [
    "Zongye Gem",
    "종예보석"
  ],
  "粽子": [
    "Zongzi",
    "종즈"
  ],
  "粽子 V1": [
    "Zongzi V1",
    "종자 V1"
  ],
  "粽子 迅": [
    "Zongzi XUN",
    "종즈 XUN"
  ],
  "粽子便当气球": [
    "Zongzi Bento Balloon",
    "종지 도시락 풍선"
  ],
  "粽子币": [
    "Zongzi Coin",
    "종즈 코인"
  ],
  "粽子气球": [
    "Zongzi Balloon",
    "종자 풍선"
  ],
  "粽子皮蛋": [
    "Zongzi Dao",
    "종지다오"
  ],
  "精灵主题气球": [
    "Elf Theme Balloon",
    "Elf 테마 풍선"
  ],
  "精灵之光": [
    "Elven Light",
    "엘프의 빛"
  ],
  "精灵之泪": [
    "Tears of the Elf",
    "요정의 눈물"
  ],
  "精灵头饰": [
    "Elf Headband",
    "요정 머리띠"
  ],
  "精灵手杖": [
    "Elf Cane",
    "엘븐 지팡이"
  ],
  "精灵护目镜": [
    "Elf Goggles",
    "엘프 고글"
  ],
  "精灵气球": [
    "Elf Balloon",
    "엘프 풍선"
  ],
  "精灵谢礼": [
    "Elf Thank You Gift",
    "엘프 감사 선물"
  ],
  "精英合金 迅": [
    "Elite Solid XUN",
    "엘리트솔리드 XUN"
  ],
  "精英合金 迅随机箱": [
    "Elite Solid XUN Random Case",
    "엘리트 솔리드 XUN 랜덤박스"
  ],
  "精英尖锋 迅": [
    "Elite Saber XUN",
    "엘리트세이버 XUN"
  ],
  "精英尖锋 迅随机箱": [
    "Elite Saber XUN Random Case",
    "엘리트 세이버 XUN 랜덤박스"
  ],
  "精英棉花糖 迅": [
    "Elite Cotton XUN",
    "엘리트코튼 XUN"
  ],
  "精英棉花糖 迅随机箱": [
    "Elite Cotton XUN Random Case",
    "엘리트코튼 XUN 랜덤박스"
  ],
  "精英爆烈 迅": [
    "Elite Burst XUN",
    "엘리트버스트 XUN"
  ],
  "精英爆烈 迅随机箱": [
    "Elite Burst Random Box",
    "엘리트 버스트 XUN 랜덤박스"
  ],
  "精英狮王": [
    "Elite Lion",
    "엘리트 라이온"
  ],
  "精英等离子 迅": [
    "Elite Plasma XUN",
    "엘리트 플라즈마 XUN"
  ],
  "精英马拉松 迅": [
    "Elite Marathon XUN",
    "엘리트마라톤 XUN"
  ],
  "精英马拉松 迅随机箱": [
    "Elite Marathon XUN Random Box",
    "엘리트 마라톤 XUN 랜덤 상자"
  ],
  "糖心橙子 9": [
    "Candy Heart Orange 9",
    "캔디 하트 오렌지 9"
  ],
  "糖果包装纸": [
    "Candy Wrappers",
    "사탕 포장지"
  ],
  "糖果红喷漆": [
    "Candy Red Paint",
    "캔디 레드 페인트"
  ],
  "糖果红染色剂": [
    "Candy Red Dye",
    "캔디레드 염색약"
  ],
  "糖罐猫": [
    "Sugar Bowl Cat",
    "슈거그릇 고양이"
  ],
  "糯米宝石": [
    "Gem of glutinous rice",
    "찹쌀의 보석"
  ],
  "素食主义鲨鱼": [
    "Vegan Shark",
    "비건 상어"
  ],
  "索尼克": [
    "Sonic",
    "소닉"
  ],
  "索尼克 V1": [
    "Sonic V1",
    "소닉 V1"
  ],
  "索尼克 더미": [
    "Sonic Dummy",
    "소닉 더미"
  ],
  "索尼克头饰": [
    "Sonic Headband",
    "소닉 머리띠"
  ],
  "索尼克气球": [
    "Sonic Balloon",
    "소닉 풍선"
  ],
  "索尼克金环": [
    "Sonic Gold Ring",
    "소닉 골드 링"
  ],
  "索菲亚": [
    "Sophia",
    "소피아"
  ],
  "索菲亚紫色喷漆": [
    "Sophia Purple Paint",
    "소피아퍼플 페인트"
  ],
  "索菲亚紫色染色剂": [
    "Sophia Purple Dye",
    "소피아퍼플 염색약"
  ],
  "索菲的礼物箱": [
    "Sophie’s Gift Box",
    "소피의 선물 상자"
  ],
  "紫晶箱": [
    "Amethyst Box",
    "자수정 상자"
  ],
  "紫石": [
    "Purple Stone",
    "퍼플스톤"
  ],
  "紫翎海盗船 Z7": [
    "Ziling Pirate Ship Z7",
    "Zi Ling해적 SHIP Z7"
  ],
  "紫色“车”宝石": [
    "Purple “Car” Gem",
    "보라색 \"자동차\" 보석"
  ],
  "紫色三尾狐": [
    "Purple three-tailed fox",
    "보라색 삼미호"
  ],
  "紫色传感器": [
    "Purple Sensor",
    "보라색 센서"
  ],
  "紫色加速器": [
    "Purple Accelerator",
    "퍼플 액셀러레이터"
  ],
  "紫色加速部件": [
    "Purple Acceleration Parts",
    "보라색 가속 부품"
  ],
  "紫色十字方向盘": [
    "Purple Cross Steering Wheel",
    "퍼플 크로스 핸들"
  ],
  "紫色变速箱": [
    "Purple Gearbox",
    "보라색 기어박스"
  ],
  "紫色名字喷漆": [
    "Purple Name Paint",
    "보라색 이름 페인트"
  ],
  "紫色喷漆": [
    "Purple Paint",
    "보라색 페인트"
  ],
  "紫色妖姬护目镜": [
    "Purple Enchantress Goggles",
    "Purple Enchantress 고글"
  ],
  "紫色安全轮胎": [
    "Purple Safety Tires",
    "보라색 안전 타이어"
  ],
  "紫色尾灯": [
    "Purple tail light",
    "보라색 후미등"
  ],
  "紫色幸运小锅": [
    "Purple Lucky Pot",
    "보라색 행운의 항아리"
  ],
  "紫色幸运手套": [
    "Purple Lucky Gloves",
    "보라색 행운의 장갑"
  ],
  "紫色染色剂": [
    "Purple Dye",
    "보라색 염색약"
  ],
  "紫色水气球": [
    "Purple Water Balloon",
    "퍼플워터 풍선"
  ],
  "紫色油泵": [
    "Purple Oil Pump",
    "보라색 오일 펌프"
  ],
  "紫色神钟": [
    "Purple Divine Bell",
    "보라색 신의 종"
  ],
  "紫色福袋": [
    "Purple Lucky Bag",
    "보라색 복주머니"
  ],
  "紫色聚能环": [
    "Purple Energy Ring",
    "퍼플 에너지 링"
  ],
  "紫色越野轮胎": [
    "Purple Off-Road Tires",
    "보라색 오프로드 타이어"
  ],
  "紫色音符宝石": [
    "Purple Note Gem",
    "퍼플 노트 젬"
  ],
  "繁盛气球": [
    "Prosperity Balloon",
    "번영 풍선"
  ],
  "繁盛炫光": [
    "Prosperity Aura",
    "번영 오라"
  ],
  "繁荣山丘头饰箱": [
    "Prosperity Hills Headband Box",
    "번영의 언덕 박스"
  ],
  "繁荣山丘平板气球": [
    "Prosperity Hills Flat Balloon",
    "번영의 언덕 플랫 풍선"
  ],
  "繁荣山丘护目镜箱": [
    "Prosperity Hills Goggles Box",
    "Prosperity Hills 고글박스"
  ],
  "繁荣山丘月饼炫光": [
    "Prosperity Hill Mooncake Aura",
    "번영의 언덕 월병 오라"
  ],
  "繁荣山丘炫光箱": [
    "Prosperity Hills Aura Box",
    "번영의 언덕 오라박스"
  ],
  "繁荣山丘特产大米": [
    "Prosperous Hill Specialty Rice",
    "번성하는 언덕 특산쌀"
  ],
  "繁荣山丘的神秘钥匙": [
    "The Mysterious Key to Prosperous Hills",
    "번영하는 언덕을 향한 신비한 열쇠"
  ],
  "红丝带幸运箱": [
    "Red Ribbon Lucky Box",
    "빨간리본 럭키박스"
  ],
  "红包": [
    "Red envelope",
    "빨간 봉투"
  ],
  "红包气球": [
    "Red envelope Balloon",
    "빨간 패킷 풍선"
  ],
  "红宝石喷漆": [
    "Ruby Paint",
    "루비 페인트"
  ],
  "红宝石头饰": [
    "Ruby Headband",
    "루비 머리띠"
  ],
  "红宝石手杖": [
    "Ruby Cane",
    "루비 지팡이"
  ],
  "红宝石染色剂": [
    "Ruby Dye",
    "루비 염색약"
  ],
  "红宝石气球": [
    "Ruby Balloon",
    "루비 풍선"
  ],
  "红宝石盒": [
    "Ruby Box",
    "루비 상자"
  ],
  "红彤彤太阳镜": [
    "Red Sunglasses",
    "빨간색 선글라스"
  ],
  "红旗 9": [
    "Red Flag 9",
    "레드 플래그 9"
  ],
  "红旗 9烈焰深红": [
    "Red Flag 9 Flame Crimson",
    "레드 플래그 9 플레임 크림슨"
  ],
  "红旗 HT+": [
    "Red Flag HT+",
    "레드 플래그 HT+"
  ],
  "红旗 V1": [
    "Red Flag V1",
    "레드 플래그 V1"
  ],
  "红旗 X": [
    "Red Flag X",
    "레드 플래그 X"
  ],
  "红旗车手栏背景": [
    "Red Flag Rider Slot Background",
    "Red Flag 행렬 배경"
  ],
  "红星宝石": [
    "Red Star Gem",
    "레드스타젬"
  ],
  "红星手杖": [
    "Red Star Cane",
    "붉은 별 지팡이"
  ],
  "红星棉花糖 V1": [
    "Red Star Cotton V1",
    "붉은 별 코튼 V1"
  ],
  "红晕护目镜": [
    "Blushing Goggles",
    "블러시 고글"
  ],
  "红暴龙": [
    "Red Tyrannosaurus",
    "빨간 티라노사우루스"
  ],
  "红柿子气球": [
    "Red Persimmon Balloon",
    "빨간 감 풍선"
  ],
  "红桃卡片宝石": [
    "Heart Card Gem",
    "하트 카드 보석"
  ],
  "红灯笼头饰": [
    "Red Lantern Headband",
    "Red Lantern 머리띠"
  ],
  "红灯笼气球": [
    "Red Lantern Balloon",
    "홍등 풍선"
  ],
  "红焰SR": [
    "Red Flame SR",
    "붉은 불꽃 SR"
  ],
  "红焰SR无限券": [
    "Hongyan SR unlimited coupons",
    "Hongyan SR 무제한 쿠폰"
  ],
  "红眼兔": [
    "Red Eyed Rabbit",
    "빨간눈토끼"
  ],
  "红粉棒棒糖 9": [
    "Red Pink Lollipop 9",
    "레드핑크 롤리팝 9"
  ],
  "红粉棒棒糖 HT+": [
    "Red Pink Lollipop HT+",
    "레드핑크 롤리팝 HT+"
  ],
  "红粉棒棒糖 HT-R": [
    "Red Pink Lollipop HT-R",
    "레드핑크 롤리팝 HT-R"
  ],
  "红绿灯手杖": [
    "Traffic Light Cane",
    "신호등 홀더"
  ],
  "红羊车 迅": [
    "Red Sheep XUN",
    "붉은 양 XUN"
  ],
  "红羽鸳鸯 Z7": [
    "Red Feather Mandarin Duck Z7",
    "붉은 깃털 원앙 Z7"
  ],
  "红翎SR": [
    "Hong Ling SR",
    "홍링 SR"
  ],
  "红翎宝石": [
    "Red Feather Gem",
    "붉은 깃털 보석"
  ],
  "红色“跑”宝石": [
    "Red “Run” Gem",
    "빨간색 \"실행\" 보석"
  ],
  "红色京剧脸谱": [
    "Red Peking Opera Mask",
    "붉은 경극 가면"
  ],
  "红色传感器": [
    "Red Sensor",
    "빨간색 센서"
  ],
  "红色元宝": [
    "Red Ingot",
    "빨간 주괴"
  ],
  "红色剪刀": [
    "Red Scissors",
    "빨간 가위"
  ],
  "红色加速部件": [
    "Red Acceleration Parts",
    "빨간 가속 부품"
  ],
  "红色变速箱": [
    "Red gearbox",
    "빨간색 기어박스"
  ],
  "红色名字喷漆": [
    "Red Name Paint",
    "빨간 이름 페인트"
  ],
  "红色喇叭": [
    "Red speaker",
    "빨간색 스피커"
  ],
  "红色喷漆": [
    "Red Paint",
    "레드 페인트"
  ],
  "红色尾灯": [
    "Red tail light",
    "빨간색 테일라이트"
  ],
  "红色心心头饰": [
    "Red Heart Headband",
    "레드하트 머리띠"
  ],
  "红色手套礼盒": [
    "Red Glove Gift Box",
    "빨간 장갑 선물 상자"
  ],
  "红色手指气球": [
    "Red Finger Balloon",
    "빨간손가락 풍선"
  ],
  "红色枫叶": [
    "Red Maple Leaf",
    "붉은 단풍잎"
  ],
  "红色染色剂": [
    "Red Dye",
    "레드 염색약"
  ],
  "红色水气球": [
    "Red Water Balloon",
    "빨간 물 풍선"
  ],
  "红色油泵": [
    "Red Oil Pump",
    "레드 오일 펌프"
  ],
  "红色浪潮": [
    "Red Wave",
    "레드 웨이브"
  ],
  "红色礼品盒": [
    "Red Gift Box",
    "빨간색 선물 상자"
  ],
  "红色礼盒": [
    "Red gift box",
    "빨간색 선물 상자"
  ],
  "红色神秘撞木": [
    "Red Mysterious Wood Hit",
    "붉은 신비한 나무 히트"
  ],
  "红色神钟": [
    "Red Divine Bell",
    "붉은 신의 종"
  ],
  "红色福袋": [
    "Red Lucky Bag",
    "빨간색 복주머니"
  ],
  "红色经典": [
    "Red Classic",
    "레드 클래식"
  ],
  "红色节日礼盒": [
    "Red Holiday Gift Box",
    "빨간 명절 선물 상자"
  ],
  "红色花种": [
    "Red flower seeds",
    "붉은 꽃 씨앗"
  ],
  "红色蝴蝶结": [
    "Red bow",
    "빨간 리본"
  ],
  "红色蝴蝶结欢迎箱": [
    "Red Bow Welcome Box",
    "빨간활 환영 상자"
  ],
  "红色购物车 9": [
    "Red Shopping Cart 9",
    "빨간 장바구니 9"
  ],
  "红色超级喇叭": [
    "Red Super Speaker",
    "레드 슈퍼 스피커"
  ],
  "红色越野轮胎": [
    "Red Off-Road Tires",
    "빨간색 오프로드 타이어"
  ],
  "红色迷你雯雯": [
    "Red Mini Wenwen",
    "레드 미니 원원"
  ],
  "红色部件箱": [
    "Red Parts Box",
    "빨간색 부품 상자"
  ],
  "红色铅笔手杖": [
    "Red Pencil Cane",
    "빨간연필 지팡이"
  ],
  "红色闹钟气球": [
    "Red Alarm Clock Balloon",
    "빨간 알람시계 풍선"
  ],
  "红色雯雯梳妆盒": [
    "Red Wenwen Dressing Box",
    "레드 원원 드레싱 박스"
  ],
  "红色马桶车 X气球": [
    "Red toilet cart X Balloon",
    "빨간 변기카트 X 풍선"
  ],
  "红色高跟鞋印迹": [
    "Red High Heels Skid Mark",
    "빨간 하이힐 스키드 마크"
  ],
  "红色魔瓶气球": [
    "Red Magic Bottle Balloon",
    "빨간색 마법병 풍선"
  ],
  "红色龙珠": [
    "Red Dragon Ball",
    "레드 드래곤볼"
  ],
  "红莲 9": [
    "Red Lotus 9",
    "레드 로터스 9"
  ],
  "红莲 HT": [
    "Guren HT",
    "구렌 HT"
  ],
  "红莲 HT LE": [
    "Guren HT LE",
    "구렌 HT LE"
  ],
  "红莲 V1": [
    "Guren V1",
    "구렌 V1"
  ],
  "红莲HTLE无限券": [
    "Red Lotus HTLE Unlimited Coupon",
    "레드로터스 HTLE 무제한 쿠폰"
  ],
  "红莲SR": [
    "Guren SR",
    "구렌 SR"
  ],
  "红萝卜头饰": [
    "Carrot Headband",
    "당근 머리띠"
  ],
  "红蓝宝石猫": [
    "Ruby Sapphire Cat",
    "루비사파이어 고양이"
  ],
  "红魔木偶师": [
    "Red Demon Puppeteer",
    "붉은 악마 인형술사"
  ],
  "红魔木偶师的礼盒": [
    "Red Demon Puppeteer Gift Box",
    "붉은 악마 인형술사의 선물 상자"
  ],
  "红鼻驯鹿车 PRO": [
    "Red Nosed Reindeer Cart PRO",
    "빨간코 순록 카트 PRO"
  ],
  "红鼻驯鹿车 R4": [
    "Red Nosed Reindeer Cart R4",
    "빨간코 순록 카트 R4"
  ],
  "红鼻驯鹿车SR": [
    "Red Nosed Reindeer SR",
    "빨간코 순록 SR"
  ],
  "红龙炫光": [
    "Red Dragon Aura",
    "레드 드래곤 오라"
  ],
  "纣王": [
    "King Zhou",
    "주왕"
  ],
  "纣王气球": [
    "King Zhou Balloon",
    "주왕 풍선"
  ],
  "约会花篮车PRO": [
    "Dating Flower Cart PRO",
    "데이트 꽃카트 PRO"
  ],
  "约顿海姆箱": [
    "Jotunheim Box",
    "요툰하임 상자"
  ],
  "纯洁天使炫光": [
    "Pure Angel Aura",
    "순수천사 오라"
  ],
  "纯洁百合": [
    "Pure Lily",
    "퓨어 릴리"
  ],
  "纯洁百合头饰": [
    "Pure Lily Headband",
    "Purity Lily 머리띠"
  ],
  "纯洁百合气球": [
    "Pure Lily Balloon",
    "퓨리티릴리 풍선"
  ],
  "纯洁百合车PRO": [
    "Pure Lily Car PRO",
    "퓨어 릴리 카 PRO"
  ],
  "纯白神钟": [
    "Pure White Divine Bell",
    "순백의 신의 종"
  ],
  "纯白羽翼": [
    "Pure white wings",
    "새하얀 날개"
  ],
  "纯白雷兽 V1": [
    "Pure White Thunder Beast V1",
    "순백의 썬더비스트 V1"
  ],
  "纯白雷兽 迅": [
    "Pure White Thunder Beast XUN",
    "순백의 천둥수 XUN"
  ],
  "纯金黑杰克气球": [
    "Pure Gold Black Jack Balloon",
    "순금 블랙 풍선"
  ],
  "纳克鲁斯": [
    "Knuckles",
    "너클"
  ],
  "纳克鲁斯 V1": [
    "Knuckles V1",
    "너클즈 V1"
  ],
  "纳克鲁斯 더미": [
    "Knuckles Dummy",
    "너클즈 더미"
  ],
  "纳克鲁斯头饰": [
    "Knuckles Headband",
    "너클 머리띠"
  ],
  "纳克鲁斯气球": [
    "Knuckles Balloon",
    "너클즈 풍선"
  ],
  "纵帆海盗船": [
    "Schooner Pirate Boat",
    "스쿠너 해적"
  ],
  "纵帆海盗船 V1": [
    "Schooner Pirate Boat V1",
    "스쿠너 해적선 V1"
  ],
  "纵帆海盗船 X": [
    "Schooner Pirate Boat X",
    "스쿠너 해적선 X"
  ],
  "纸鸢炫光": [
    "Paper Kite Aura",
    "종이연 오라"
  ],
  "线团小猫头饰": [
    "Kitten Headband",
    "실뭉치 고양이 머리띠"
  ],
  "线团小猫气球": [
    "Balloon kitten",
    "고양이 풍선"
  ],
  "练习用竞速车 9": [
    "Practice racing car 9",
    "레이싱카 연습 9"
  ],
  "练习用道具车 9": [
    "Practice Car 9",
    "연습차 9"
  ],
  "绅士浣熊气球": [
    "Gentleman Raccoon Balloon",
    "신사 너구리 풍선"
  ],
  "织女黑妞气球": [
    "Dizni Balloon",
    "Weaver Girl디지니 풍선"
  ],
  "终极部件 V1基础箱": [
    "Ultimate Parts V1 Basic Box",
    "Ultimate Parts V1 기본 박스"
  ],
  "终极部件 X": [
    "Ultimate Parts X",
    "얼티밋 파츠 X"
  ],
  "终结者 HT+": [
    "Terminator HT+",
    "터미네이터 HT+"
  ],
  "终结者HT白色": [
    "Terminator HT White",
    "터미네이터 HT 화이트"
  ],
  "终结者HT黑色": [
    "Terminator HT Black",
    "터미네이터 HT 블랙"
  ],
  "终结者PRO": [
    "Terminator PRO",
    "터미네이터 PRO"
  ],
  "终结者SR": [
    "Terminator SR",
    "터미네이터 SR"
  ],
  "终结者SR-LE": [
    "Terminator SR-LE",
    "터미네이터 SR-LE"
  ],
  "终结者护目镜": [
    "Terminator Goggles",
    "터미네이터 고글"
  ],
  "终结者气球": [
    "Terminator Balloon",
    "터미네이터 풍선"
  ],
  "经典引擎卡片": [
    "Classic Engine Card",
    "클래식 엔진 카드"
  ],
  "经典敞篷跑车": [
    "Classic Roadster",
    "클래식 로드스터"
  ],
  "结婚礼服": [
    "Wedding Dress",
    "웨딩드레스"
  ],
  "给力气球": [
    "Awesome Balloon",
    "최고야 풍선"
  ],
  "绯影 迅": [
    "Scarlet Shadow XUN",
    "진홍 그림자 XUN"
  ],
  "绵羊角头饰": [
    "Sheep Horn Headband",
    "양뿔 머리띠"
  ],
  "绿乌龟": [
    "Green Turtle",
    "녹색거북"
  ],
  "绿叶启动器": [
    "Green Leaf Starter",
    "그린 리프 스타터"
  ],
  "绿叶启动器气球": [
    "Greenleaf Starter Balloon",
    "그린 리프 스타터 풍선"
  ],
  "绿叶手杖": [
    "Greenleaf Cane",
    "Green Leaf 지팡이"
  ],
  "绿柳箱": [
    "Green Willow Box",
    "녹색 버드나무 상자"
  ],
  "绿树叶印迹": [
    "Green Leaves Skid Mark",
    "녹색 잎스키드 마크"
  ],
  "绿树叶头饰": [
    "Green Leaves Headband",
    "녹색 잎사귀"
  ],
  "绿水灵气球": [
    "Green and Watery Balloon",
    "초록 물정령 풍선"
  ],
  "绿水灵珠": [
    "Green Water Pearl",
    "그린 워터 펄"
  ],
  "绿水灵皮蛋": [
    "Green Water Spirit Dao",
    "초록물정령다오"
  ],
  "绿石": [
    "Greenstone",
    "그린스톤"
  ],
  "绿色“丁”宝石": [
    "Green “Ding” Gemstone",
    "녹색 \"딩\" 보석"
  ],
  "绿色传感器": [
    "Green Sensor",
    "녹색 센서"
  ],
  "绿色加速器": [
    "Green Accelerator",
    "그린 액셀러레이터"
  ],
  "绿色加速部件": [
    "Green acceleration parts",
    "녹색 가속 부품"
  ],
  "绿色十字方向盘": [
    "Green cross steering wheel",
    "그린 크로스 핸들"
  ],
  "绿色变速箱": [
    "Green Gearbox",
    "녹색 기어박스"
  ],
  "绿色名字喷漆": [
    "Green Name Paint",
    "녹색 이름 페인트"
  ],
  "绿色喷漆": [
    "Green Paint",
    "그린 페인트"
  ],
  "绿色安全轮胎": [
    "Green Safety Tires",
    "친환경 안전 타이어"
  ],
  "绿色宝石": [
    "Green Gemstone",
    "녹색 보석"
  ],
  "绿色尾灯": [
    "Green tail light",
    "녹색 후미등"
  ],
  "绿色幸运手套": [
    "Green Lucky Gloves",
    "녹색 행운의 장갑"
  ],
  "绿色手套气球": [
    "Green Gloves Balloon",
    "녹색 장갑 풍선"
  ],
  "绿色手套礼盒": [
    "Green Gloves Gift Box",
    "녹색 장갑 선물 상자"
  ],
  "绿色星星": [
    "Green Star",
    "그린스타"
  ],
  "绿色染色剂": [
    "Green Dye",
    "그린 염색약"
  ],
  "绿色水气球": [
    "Green Water Balloon",
    "그린워터 풍선"
  ],
  "绿色水气球(VIP专用)": [
    "Green Water Balloon (VIP only)",
    "녹색 물 풍선(VIP 전용)"
  ],
  "绿色油泵": [
    "Green Oil Pump",
    "그린 오일 펌프"
  ],
  "绿色礼盒": [
    "Green Gift Box",
    "녹색 선물 상자"
  ],
  "绿色神钟": [
    "Green Divine Bell",
    "녹색 신성한 종"
  ],
  "绿色神钟撞木": [
    "Green divine clock hits wood",
    "녹색 신성한 시계가 나무에 닿습니다."
  ],
  "绿色福袋": [
    "Green Lucky Bag",
    "녹색 복주머니"
  ],
  "绿色聚能环": [
    "Green Energy Ring",
    "그린에너지링"
  ],
  "绿色药剂": [
    "Green Potion",
    "녹색 물약"
  ],
  "绿色蜡笔头饰": [
    "Green Crayon Headband",
    "초록 크레용 머리띠"
  ],
  "绿色越野轮胎": [
    "Green Off-Road Tires",
    "그린 오프로드 타이어"
  ],
  "绿色龙珠": [
    "Green Dragon Ball",
    "그린 드래곤볼"
  ],
  "绿苗手杖": [
    "Green Seedling Cane",
    "그린 미아오 지팡이"
  ],
  "绿苗种子": [
    "Green Seedling Seeds",
    "녹색 모종 씨앗"
  ],
  "绿苗袋": [
    "Green seedling bag",
    "녹색 모종 가방"
  ],
  "绿苗袋头饰": [
    "Green Seedling Bag Headband",
    "초록 새싹 주머니 머리띠"
  ],
  "缤纷圣诞圈": [
    "Colorful Christmas Circle",
    "화려한 크리스마스 서클"
  ],
  "网吧一周年头饰": [
    "Internet Cafe 1st Anniversary Headband",
    "인터넷카페 1주년 머리띠"
  ],
  "网吧一周年手杖": [
    "Internet Cafe 1st Anniversary Cane",
    "인터넷카페 1주년 지팡이"
  ],
  "网吧一周年气球": [
    "Internet Cafe 1st Anniversary Balloon",
    "인터넷카페 1주년 풍선"
  ],
  "网吧头饰": [
    "Internet Cafe Headband",
    "인터넷카페 머리띠"
  ],
  "网吧气球": [
    "Internet Cafe Balloon",
    "인터넷카페 풍선"
  ],
  "网吧特权卡": [
    "Internet Cafe Privilege Card",
    "인터넷카페 특전카드"
  ],
  "罗拉": [
    "Lola",
    "롤라"
  ],
  "罗拉气球": [
    "Lola Balloon",
    "롤라 풍선"
  ],
  "罗拉的护目镜": [
    "Lola’s Goggles",
    "롤라의 고글"
  ],
  "罗拉的特快包裹": [
    "Lola’s express parcel",
    "롤라에 대한 특급 소포"
  ],
  "罗拉的配送印章": [
    "Lola’s delivery stamp",
    "롤라 배송 스탬프"
  ],
  "罗拉魔女帽头饰": [
    "Lola Witch Hat Headband",
    "롤라마녀모자 머리띠"
  ],
  "罗杰": [
    "Roger",
    "로저"
  ],
  "罗杰气球": [
    "Roger Balloon",
    "로저 풍선"
  ],
  "罗汉鱼": [
    "Ohan fish",
    "오한 물고기"
  ],
  "羊皮纸宝石": [
    "Parchment Gem",
    "양피지 보석"
  ],
  "羊羊": [
    "Sheep",
    "양"
  ],
  "羊羊 9": [
    "Yangyang 9",
    "양양 9"
  ],
  "羊羊宝宝": [
    "Sheep Bazzi",
    "양양배찌"
  ],
  "羊羊护目镜": [
    "Sheep Goggles",
    "양 고글"
  ],
  "羊羊皮蛋": [
    "Yang Yang Dao",
    "양양다오"
  ],
  "羊羊皮蛋气球": [
    "Yangyang Dao Balloon",
    "양양다오 풍선"
  ],
  "羊羊黑妞": [
    "Yang Yang Dizni",
    "양양디지니"
  ],
  "羊羊黑妞气球": [
    "Dizni Balloon",
    "양양디지니 풍선"
  ],
  "美乐蒂": [
    "Melody",
    "멜로디"
  ],
  "美乐蒂头饰": [
    "Melody Headband",
    "마이멜로디 머리띠"
  ],
  "美乐蒂气球": [
    "Melody Balloon",
    "멜로디 풍선"
  ],
  "美人权杖": [
    "Beauty Staff",
    "뷰티 스태프"
  ],
  "美人皇冠": [
    "Beauty Crown",
    "뷰티 크라운"
  ],
  "美人鱼雯雯": [
    "Mermaid Wenwen",
    "인어원원"
  ],
  "美作奇奇": [
    "Meizuo Kiki",
    "메이쭤 키키"
  ],
  "美作奇奇气球": [
    "Meizuo Kiki Balloon",
    "메이가 키 풍선"
  ],
  "美味粽子气球": [
    "Delicious Zongzi Balloon",
    "맛있는 쌀만두 풍선"
  ],
  "美味菠萝 9": [
    "Delicious Pineapple 9",
    "맛있는 파인애플 9"
  ],
  "美年达气球": [
    "Mirinda Balloon",
    "미린다 풍선"
  ],
  "美年达车牌": [
    "Mirinda license plate",
    "미린다 번호판"
  ],
  "美式咖啡手杖": [
    "Americano Cane",
    "아메리카노 커피 지팡이"
  ],
  "美术笔 X": [
    "Art Pen X",
    "아트펜 X"
  ],
  "美术笔印迹": [
    "Art Pen Skid Mark",
    "아트펜 스키드 마크"
  ],
  "美猴王": [
    "Monkey King",
    "몽키 킹"
  ],
  "美玲": [
    "Meiling",
    "메이링"
  ],
  "美玲气球": [
    "Meiling Balloon",
    "메이링 풍선"
  ],
  "美羊羊 Z7": [
    "Tibbie Z7",
    "미양양 Z7"
  ],
  "美羊羊 Z7 SE": [
    "Tibbie Z7 SE",
    "미양양 Z7 SE"
  ],
  "美羊羊头饰": [
    "Tibbie Headband",
    "미양양 머리띠"
  ],
  "美羊羊宠物": [
    "Tibbie Pet",
    "미양양애완동물"
  ],
  "美美": [
    "Meimei",
    "메이메이"
  ],
  "羽毛头饰": [
    "Feather Headband",
    "깃털 머리띠"
  ],
  "羽毛笔手杖": [
    "Quill Cane",
    "퀼펜 지팡이"
  ],
  "翅膀炫光齿轮": [
    "Wing Aura Gear",
    "Wings 오라기어"
  ],
  "翔龙炫光": [
    "Xianlong Aura",
    "샹롱 오라"
  ],
  "翠绿炫光": [
    "Emerald Aura",
    "에메랄드 오라"
  ],
  "翼龙": [
    "Pterosaur",
    "익룡"
  ],
  "翼龙王": [
    "Pterodactyl King",
    "익룡왕"
  ],
  "翼龙王翅膀": [
    "Pterodactyl King Wings",
    "익룡 왕 날개"
  ],
  "翼龙翅膀": [
    "Pterodactyl Wings",
    "익룡 날개"
  ],
  "耀竹绿喷漆": [
    "Yaozhu Green Paint",
    "뱀부 그린 페인트"
  ],
  "耀竹飞板 迅": [
    "Yaozhu Board XUN",
    "야오주 보드 XUN"
  ],
  "耀竹飞车 迅": [
    "Yaozhu Racer XUN",
    "야오주 레이서 XUN"
  ],
  "老爷车": [
    "Classic Car",
    "클래식 자동차"
  ],
  "老虎 9": [
    "Tiger 9",
    "타이거 9"
  ],
  "老虎 HT+": [
    "Tiger HT+",
    "타이거 HT+"
  ],
  "老虎头饰": [
    "Tiger Headband",
    "호랑이 머리띠"
  ],
  "老虎气球": [
    "Tiger Balloon",
    "호랑이 풍선"
  ],
  "老虎皮蛋": [
    "Tiger Dao",
    "타이거다오"
  ],
  "老虎面具": [
    "Tiger Mask",
    "호랑이 마스크"
  ],
  "考拉": [
    "Koala",
    "코알라"
  ],
  "考拉护目镜": [
    "Koala Goggles",
    "코알라 고글"
  ],
  "考试祈愿气球": [
    "Exam Prayer Balloon",
    "시험기도 풍선"
  ],
  "联赛足球气球": [
    "League Football Balloon",
    "리그 축구 풍선"
  ],
  "肥胖的曼波鱼": [
    "Fat Mambo",
    "뚱뚱한 맘보"
  ],
  "胆小的曼波鱼": [
    "Timid Mambo",
    "소심한 맘보"
  ],
  "胖墩": [
    "Kephi",
    "케피"
  ],
  "胖墩SR": [
    "Kephi SR",
    "케피SR"
  ],
  "胖墩专用车PRO": [
    "Kephi Special Car PRO",
    "케피특수목적차량 PRO"
  ],
  "胖墩书包": [
    "Kephi School Bag",
    "케피 책가방"
  ],
  "胖墩企鹅": [
    "Kephi Penguin",
    "케피펭귄"
  ],
  "胖墩传统唐装": [
    "Kephi Traditional Tang Suit",
    "케피 전통 당나라 옷"
  ],
  "胖墩冰霜必杀技": [
    "Kephi Frost Special Move",
    "케피 프로스트 필살기"
  ],
  "胖墩南瓜气球": [
    "Kephi Pumpkin Balloon",
    "케피호박 풍선"
  ],
  "胖墩南瓜装": [
    "Kephi Pumpkin Outfit",
    "케피호박옷"
  ],
  "胖墩坦克车 Z7+": [
    "Kephi Tank Vehicle Z7+",
    "케피탱크차량 Z7+"
  ],
  "胖墩坦克车无限券": [
    "Kephi tank vehicle unlimited coupons",
    "케피탱크 무제한 쿠폰"
  ],
  "胖墩望月气球": [
    "Kephi Watching the Moon Balloon",
    "케피달을보며 풍선"
  ],
  "胖墩气球": [
    "Kephi Balloon",
    "케피 풍선"
  ],
  "胖墩猫头鹰气球": [
    "Kephi Owl Balloon",
    "케피올빼미 풍선"
  ],
  "胖墩猫头鹰装": [
    "Kephi Owl Outfit",
    "케피올빼미 의상"
  ],
  "胖墩的幸运宝石": [
    "Kephi’s Lucky Gem",
    "케피의 행운의 보석"
  ],
  "胖墩的幸运宝石气球": [
    "Kephi’s Lucky Gem Balloon",
    "케피의 행운의 보석 풍선"
  ],
  "胖墩计划 迅": [
    "Kephi Project XUN",
    "케피Plan XUN"
  ],
  "胜利的V气球": [
    "Victorious V Balloon",
    "승리의 뷔 풍선"
  ],
  "胡萝卜头饰": [
    "Carrot Headband",
    "당근 머리띠"
  ],
  "胡萝卜手杖": [
    "Carrot Cane",
    "당근 지팡이"
  ],
  "胡萝卜扳手手杖": [
    "Carrot Wrench Cane",
    "당근 렌치 지팡이"
  ],
  "胡萝卜火箭气球": [
    "Carrot Rocket Balloon",
    "당근로켓 풍선"
  ],
  "胡萝卜火箭炫光": [
    "Carrot Rocket Aura",
    "당근 로켓 오라"
  ],
  "胡萝卜火箭车牌": [
    "Carrot Rocket License Plate",
    "당근 로켓 번호판"
  ],
  "胡萝卜燃料": [
    "Carrot Fuel",
    "당근 연료"
  ],
  "胡萝卜车牌": [
    "Carrot license plate",
    "당근 번호판"
  ],
  "胡萝卜飞船 V1": [
    "Carrot Spaceship V1",
    "당근 우주선 V1"
  ],
  "胶鞋气球": [
    "Rubber Shoes Balloon",
    "고무신 풍선"
  ],
  "胶鞋车 9": [
    "Rubber Shoe Cart 9",
    "고무신 카트 9"
  ],
  "胶鞋车 9（网吧）": [
    "Rubber Shoe Cart 9 (Internet Cafe)",
    "고무신카트9 (인터넷카페)"
  ],
  "胶鞋车 HT": [
    "Rubber Shoe Cart HT",
    "고무신 카트 HT"
  ],
  "胶鞋车 V1": [
    "Rubber Shoe Car V1",
    "고무신 자동차 V1"
  ],
  "胶鞋车 V1卡片": [
    "Rubber Shoe Car V1 Card",
    "고무신 자동차 V1 카드"
  ],
  "胶鞋车 X": [
    "Rubber Shoe Cart X",
    "고무신장차X"
  ],
  "胶鞋车 Z7": [
    "Rubber Shoe Car Z7",
    "고무신 자동차 Z7"
  ],
  "胶鞋车PRO": [
    "Rubber Shoe Car PRO",
    "고무신 자동차 PRO"
  ],
  "胶鞋车SR": [
    "Rubber Shoe Car SR",
    "고무신 자동차 SR"
  ],
  "能源启动器": [
    "Energy Starter",
    "에너지 스타터"
  ],
  "能源启动器气球": [
    "Energy Starter Balloon",
    "에너지스타터 풍선"
  ],
  "能源气球": [
    "Energy Balloon",
    "에너지 풍선"
  ],
  "能源礼盒": [
    "Energy Gift Box",
    "에너지 선물 상자"
  ],
  "能量生产器头饰": [
    "Energy Generator Headband",
    "에너지 발전기 머리띠"
  ],
  "自拍杆手杖": [
    "Selfie Stick Cane",
    "셀카봉 지팡이"
  ],
  "自由女神像气球": [
    "Statue of Liberty Balloon",
    "자유의 여신상 풍선"
  ],
  "自由宝宝": [
    "Freedom Bazzi",
    "자유의 배찌"
  ],
  "自由宝宝护目镜": [
    "Free Bazzi Goggles",
    "무료배찌 고글"
  ],
  "自由宝宝气球": [
    "Free Bazzi Balloon",
    "무료배찌 풍선"
  ],
  "自由火炬手杖": [
    "Free Torch Cane",
    "무료 횃불 지팡이"
  ],
  "自由王冠头饰": [
    "Free Crown Headband",
    "자유의 왕관 머리띠"
  ],
  "致命一击+100%卡片": [
    "Critical Strike +100% Card",
    "치명타율 +100% 카드"
  ],
  "致命一击+150%卡片": [
    "Critical Strike +150% Card",
    "치명타율 +150% 카드"
  ],
  "致命一击+50%卡片": [
    "Critical strike +50% card",
    "치명타율 +50% 카드"
  ],
  "臼齿气球": [
    "Molar Balloon",
    "어금니 풍선"
  ],
  "舌尖上的宝宝气球": [
    "Bazzi Balloon on the tip of the tongue",
    "배찌 풍선 혀 끝에"
  ],
  "舌尖上的皮蛋气球": [
    "Dao Balloon on the tip of your tongue",
    "다오 풍선 혀 끝에"
  ],
  "舌尖上的跑跑打折券": [
    "Paopao discount coupons on the tip of your tongue",
    "혀 끝에 맴도는 파오파오 할인쿠폰"
  ],
  "舌尖上的黑妞气球": [
    "Dizni Balloon on the tip of the tongue",
    "디지니 풍선 혀 끝에"
  ],
  "舞狮宝盒": [
    "Lion Dance Treasure Box",
    "사자춤 보물상자"
  ],
  "舞狮气球": [
    "Lion Dance Balloon",
    "사자춤 풍선"
  ],
  "舞狮蕾蕾": [
    "Lion Dance Leilei",
    "사자춤 레일레이"
  ],
  "舞狮蕾蕾气球": [
    "Lion Dance Leilei Balloon",
    "사자춤 레일레이 풍선"
  ],
  "舞狮车 HT": [
    "Lion Dance Car HT",
    "라이온 댄스카 HT"
  ],
  "舞狮车 V1": [
    "Lion Dance Car V1",
    "라이온 댄스카 V1"
  ],
  "舞狮车PRO": [
    "Lion Dance Car PRO",
    "라이온 댄스카 PRO"
  ],
  "航母 9": [
    "Aircraft Carrier 9",
    "항공모함 9호"
  ],
  "航母 HT": [
    "Aircraft Carrier HT",
    "항공모함 HT"
  ],
  "航母 HT特别版": [
    "Aircraft Carrier HT Special Edition",
    "항공모함 HT 스페셜 에디션"
  ],
  "航母HT引擎": [
    "Aircraft Carrier HT Engine",
    "항공모함 HT 엔진"
  ],
  "航母HT无限券": [
    "Aircraft Carrier HT Unlimited Coupon",
    "항공모함 HT 무제한 쿠폰"
  ],
  "航母HT炮塔": [
    "Aircraft Carrier HT Turret",
    "항공모함 HT 포탑"
  ],
  "航母HT舵手": [
    "Aircraft Carrier HT Helmsman",
    "항공모함 HT Helmsman"
  ],
  "航母HT船体": [
    "Aircraft Carrier HT Hull",
    "항공모함 HT 선체"
  ],
  "舰长神秘工头": [
    "Captain Mysterious Foreman",
    "수수께끼 선장의 반장"
  ],
  "船桨": [
    "Oar",
    "오"
  ],
  "船桨头饰": [
    "Paddle Headband",
    "노 머리띠"
  ],
  "船桨宝石": [
    "Oar Gem",
    "노 보석"
  ],
  "船锚手杖": [
    "Anchor Cane",
    "앵커 지팡이"
  ],
  "艾丽": [
    "Ellie",
    "엘리"
  ],
  "艾丽护目镜": [
    "Ellie Goggles",
    "엘리 고글"
  ],
  "艾佛德面具": [
    "Ephrod Mask",
    "에포드마스크"
  ],
  "艾尔迪": [
    "Aldi",
    "알디"
  ],
  "艾露娜": [
    "Eluna",
    "엘루나"
  ],
  "艾露娜气球": [
    "Eluna Balloon",
    "엘루나 풍선"
  ],
  "节奏图谱车手栏背景": [
    "Rhythm Map Rider Slot Background",
    "Rhythm Map라이더 흔들리는 배경"
  ],
  "节宝石": [
    "Gemstone",
    "보석"
  ],
  "节拍器气球": [
    "Metronome Balloon",
    "메트로놈 풍선"
  ],
  "芬达气球": [
    "Fanta Balloon",
    "환타 풍선"
  ],
  "芬达车牌": [
    "Fanta license plate",
    "환타 번호판"
  ],
  "花束手杖": [
    "Flower Bouquet Cane",
    "꽃다발 지팡이"
  ],
  "花泽皮蛋": [
    "Huaze Dao",
    "화쩌 다오"
  ],
  "花泽皮蛋气球": [
    "Huaze Dao Balloon",
    "화쩌 다오 풍선"
  ],
  "花环头饰": [
    "Garland Headband",
    "꽃 화환 머리띠"
  ],
  "花瓣炫光": [
    "Petals Aura",
    "꽃잎 오라"
  ],
  "花盆气球": [
    "Flower Pot Balloon",
    "화분 풍선"
  ],
  "花纹蛇": [
    "Patterned Snake",
    "무늬 뱀"
  ],
  "花蘑菇气球": [
    "Orange Mushroom Balloon",
    "주황버섯 풍선"
  ],
  "花蝴蝶气球": [
    "Butterfly Balloon",
    "꽃나비 풍선"
  ],
  "花蝶印迹": [
    "Huadie Skid Mark",
    "꽃 나비 앵커 마크"
  ],
  "花蝶气球": [
    "Floral Butterfly Balloon",
    "꽃나비 풍선"
  ],
  "花车自选券": [
    "Float Voucher",
    "플로트 바우처"
  ],
  "花鞋车 迅": [
    "Flower Shoe Car XUN",
    "꽃신발차 XUN"
  ],
  "花香炫光": [
    "Floral Aura",
    "꽃무늬 오라"
  ],
  "苍蝇": [
    "Flies",
    "파리"
  ],
  "苏醒 北海巨妖": [
    "Awakening the Kraken",
    "크라켄 깨우기"
  ],
  "苗苗飞行宠物": [
    "Miaomiao Flying Pet",
    "미아오미아오 비행 애완동물"
  ],
  "英国宝石": [
    "British Gems",
    "영국 보석"
  ],
  "苹果头饰": [
    "Apple Headband",
    "Apple 머리띠"
  ],
  "苹果气球": [
    "Apple Balloon",
    "애플 풍선"
  ],
  "茉莉安": [
    "Morrighan",
    "모리안"
  ],
  "茉莉安气球": [
    "Morrighan Balloon",
    "모리안 풍선"
  ],
  "茜茜": [
    "Cici",
    "시시"
  ],
  "茜茜手杖": [
    "Cici Cane",
    "시시 지팡이"
  ],
  "茜茜新年装": [
    "Cici New Year Outfit",
    "시시새해 의상"
  ],
  "茜茜气球": [
    "Cici Balloon",
    "시시 풍선"
  ],
  "茜茜游泳装": [
    "Cici Swimwear",
    "시시수영복"
  ],
  "茶杯宝石": [
    "Teacup Gem",
    "찻잔 보석"
  ],
  "茶杯犬宠物": [
    "Teacup Dog Pet",
    "티컵 강아지 펫"
  ],
  "茶杯犬永久兑换券": [
    "Teacup Dog Permanent Exchange Coupon",
    "티컵독 영구 교환권"
  ],
  "茶色防尘镜": [
    "Brown dust-proof mirror",
    "브라운 방진거울"
  ],
  "草绿色浪潮": [
    "Grass green wave",
    "잔디 그린 웨이브"
  ],
  "草莓棒棒糖": [
    "Strawberry Lollipop",
    "딸기롤리팝"
  ],
  "草莓甜甜圈": [
    "Strawberry Donuts",
    "딸기 도넛"
  ],
  "草莓蛋筒头饰": [
    "Strawberry Cone Headband",
    "딸기콘 머리띠"
  ],
  "荣尊 9": [
    "Rongzun 9",
    "롱준 9"
  ],
  "荣尊888车牌": [
    "Rongzun 888 license plate",
    "Rongzun 888 번호판"
  ],
  "荣尊88头饰": [
    "Rongzun 88 Headband",
    "Rongzun 88 머리띠"
  ],
  "荣尊88气球": [
    "Rongzun88 Balloon",
    "롱준88 풍선"
  ],
  "荣耀 9": [
    "Glory 9",
    "글로리 9"
  ],
  "荧光黄喷漆": [
    "Fluorescent Yellow Paint",
    "형광 노란색 페인트"
  ],
  "荧光黄染色剂": [
    "Fluorescent Yellow Dye",
    "형광황색 염색약"
  ],
  "药剂印迹": [
    "Pharmacion Skid Mark",
    "제약 분야의 후크"
  ],
  "药剂炫光": [
    "Pharmacion Aura",
    "제약 오라"
  ],
  "药剂车牌": [
    "Pharmaceutical License Plate",
    "의약품 번호판"
  ],
  "荷叶": [
    "Lotus leaf",
    "연잎"
  ],
  "荷鲁斯之眼": [
    "Eye of Horus",
    "호루스의 눈"
  ],
  "莉亚": [
    "Leah",
    "리아"
  ],
  "莉莉": [
    "Lily",
    "백합"
  ],
  "莉莉炫光": [
    "Lily Aura",
    "릴리 오라"
  ],
  "莫德雷德": [
    "Mordred",
    "모드레드"
  ],
  "莫德雷德暗紫色喷漆": [
    "Mordred Dark Purple Paint",
    "모드레드짙은 보라색 페인트"
  ],
  "莫德雷德暗紫色染色剂": [
    "Mordred Dark Purple Dye",
    "모드레드Dark Purple 염색약"
  ],
  "莫德雷德气球": [
    "Mordred Balloon",
    "모드레드 풍선"
  ],
  "莫曼": [
    "Moman",
    "모만"
  ],
  "莫曼气球": [
    "Moman Balloon",
    "모만 풍선"
  ],
  "莫曼的夏威夷印迹": [
    "Moman’s Hawaiian Skid Mark",
    "모만의 하와이안 크롬 마크"
  ],
  "莫格瑞": [
    "Moguri",
    "모구리"
  ],
  "莫格瑞军团兵": [
    "Moguri Soldier",
    "모구리 군단병"
  ],
  "莫格瑞军团兵 A": [
    "Moguri Soldier A",
    "모구리군병 A"
  ],
  "莫格瑞军团兵 B": [
    "Moguri Soldier B",
    "모구리군병 B"
  ],
  "莫格瑞军团兵 C": [
    "Moguri Soldier C",
    "모구리군병 C"
  ],
  "莫格瑞军团兵卡片": [
    "Moguri Soldier Card",
    "모구리군병카드"
  ],
  "莫格瑞军团兵宝石": [
    "Moguri Soldier Gem",
    "모구리군병 보석"
  ],
  "莫格瑞军团兵护目镜": [
    "Moguri Soldier Goggles",
    "모구리군병 고글"
  ],
  "莫格瑞军团兵飞宠": [
    "Moguri Legion Soldier Flying Pet",
    "모구리 군단병 플라잉펫"
  ],
  "莫格瑞护目镜": [
    "Moguri Goggles",
    "모구리 고글"
  ],
  "莫格瑞棕色喷漆": [
    "Moguri Brown Paint",
    "모구리브라운 페인트"
  ],
  "莫格瑞棕色染色剂": [
    "Moguri Brown Dye",
    "모구리갈색 염색약"
  ],
  "莫格瑞气球": [
    "Moguri Balloon",
    "모구리 풍선"
  ],
  "莱恩": [
    "Ryan",
    "라이언"
  ],
  "莱恩气球": [
    "Ryan Balloon",
    "라이언 풍선"
  ],
  "莲花气球": [
    "Lotus Balloon",
    "연꽃 풍선"
  ],
  "莲蓉月饼气球": [
    "Lotus Paste Mooncake Balloon",
    "연꽃 월병 풍선"
  ],
  "获胜者代币": [
    "Winner Token",
    "우승자 토큰"
  ],
  "菊花": [
    "Chrysanthemum",
    "국화"
  ],
  "菖蒲手杖": [
    "Calamus Cane",
    "창포 지팡이"
  ],
  "菖蒲气球": [
    "Calamus Balloon",
    "창포 풍선"
  ],
  "菜鸟": [
    "Rookie",
    "신인"
  ],
  "菜鸟士兵": [
    "Rookie Soldier",
    "신인병사"
  ],
  "菜鸟头饰": [
    "Rookie Headband",
    "신인 머리띠"
  ],
  "菜鸟气球": [
    "Rookie Balloon",
    "신인 풍선"
  ],
  "菜鸟车手头饰": [
    "Rookie Rider Headband",
    "초보 라이더 머리띠"
  ],
  "菜鸟车手气球": [
    "Rookie Driver Balloon",
    "신인 라이더 풍선"
  ],
  "菠萝串串手杖": [
    "Pineapple Skewers Cane",
    "파인애플 꼬치 지팡이"
  ],
  "菠萝手杖": [
    "Pineapple Cane",
    "파인애플 지팡이"
  ],
  "菠萝护目镜": [
    "Pineapple Goggles",
    "파인애플 고글"
  ],
  "菠萝气球": [
    "Pineapple Balloon",
    "파인애플 풍선"
  ],
  "萌士奇气球": [
    "Mengshiqi Balloon",
    "멍시치 풍선"
  ],
  "萌新炫光": [
    "Cute new Aura",
    "귀엽고 새로운 오라"
  ],
  "萌熊头饰": [
    "Cute Bear Headband",
    "귀여운 곰돌이"
  ],
  "萌熊脸气球": [
    "Cute Bear Face Balloon",
    "귀여운 곰 얼굴 풍선"
  ],
  "萌竹熊猫头饰": [
    "Cute Bamboo Panda Headband",
    "귀여운 대나무 판다"
  ],
  "萌竹熊猫气球": [
    "Cute Bamboo Panda Balloon",
    "귀여운 대나무 판다 풍선"
  ],
  "萌虎头饰": [
    "Cute Tiger Headband",
    "귀여운 호랑이 새끼"
  ],
  "萌虎脸气球": [
    "Cute Tiger Face Balloon",
    "귀여운 호랑이 얼굴 풍선"
  ],
  "萝卜头饰": [
    "Carrot Headband",
    "무 머리띠"
  ],
  "营养牛奶": [
    "Nutritional milk",
    "영양우유"
  ],
  "萨维奇": [
    "Savage",
    "야만인"
  ],
  "萱草花": [
    "Hemerocallis flower",
    "헤메로칼리스 꽃"
  ],
  "落入钓鱼池的品克缤": [
    "Pink Bean falling into the fishing pond",
    "낚시터에 빠진 핑크빈"
  ],
  "葫芦瓶碎片": [
    "Gourd Bottle Fragment",
    "조롱박 병Fragment"
  ],
  "葱头": [
    "Ethen",
    "에띠"
  ],
  "葱头SR": [
    "Ethen SR",
    "에띠SR"
  ],
  "葱头气球": [
    "Ethen Balloon",
    "에띠 풍선"
  ],
  "葱头的合成保护锁": [
    "Ethen’s Synthetic Protection Lock",
    "에띠용 합성 보호 잠금장치"
  ],
  "葱头的幸运宝石": [
    "Ethen’s Lucky Gem",
    "에띠의 행운의 보석"
  ],
  "葱头的幸运宝石气球": [
    "Ethen’s Lucky Gem Balloon",
    "에띠의 행운의 보석 풍선"
  ],
  "葱头的才能印章": [
    "Ethen’s Seal of Talent",
    "에띠의 재능인장"
  ],
  "葱头的扳手": [
    "Ethen’s Wrench",
    "에띠의 렌치"
  ],
  "葱头的时限合成卡": [
    "Ethen’s time-limited synthesis card",
    "에띠의 기간한정 합성카드"
  ],
  "葱头的深度研究零件": [
    "Ethen's Advanced Research Parts",
    "에띠의 심화 연구 부품"
  ],
  "葱头的研究零件": [
    "Ethen's Research Parts",
    "에띠의 연구 부품"
  ],
  "葱头的芯片": [
    "Ethen’s chip",
    "에띠의 칩"
  ],
  "葱头的螺栓": [
    "Ethen’s Bolt",
    "에띠용 볼트"
  ],
  "葱头磁铁必杀技": [
    "Ethen's Magnet Special Move",
    "에띠의 자석 필살기"
  ],
  "葱头计划 迅": [
    "Ethen Project XUN",
    "에띠 프로젝트 XUN"
  ],
  "葱头赤马装": [
    "Ethen red horse outfit",
    "에띠빨간 말 의상"
  ],
  "葱头部件箱": [
    "Ethen Parts Box",
    "에띠부품박스"
  ],
  "葱头金枪鱼寿司装": [
    "Ethen Tuna Sushi Outfit",
    "에띠 참치 초밥 의상"
  ],
  "葱妹": [
    "Onion Girl",
    "양파 소녀"
  ],
  "葱妹气球": [
    "Congmei Balloon",
    "콩메이 풍선"
  ],
  "葱妹的幸运宝石": [
    "Congmei’s lucky gem",
    "콩메이의 행운의 보석"
  ],
  "葱妹的幸运宝石气球": [
    "Congmei’s lucky gem Balloon",
    "콩메이의 행운의 보석 풍선"
  ],
  "葱妹绿喷漆": [
    "Onion Girl Green Paint",
    "양파 소녀 초록 페인트"
  ],
  "葱妹绿染色剂": [
    "Onion Girl Green Dye",
    "양파소녀 그린 염색약"
  ],
  "蒲公英头饰": [
    "Dandelion Headband",
    "민들레 머리띠"
  ],
  "蒸汽朋克狂人": [
    "Steampunk Maniac",
    "스팀펑크 미치광이"
  ],
  "蒸汽火车 V1": [
    "Steam Train V1",
    "증기열차 V1"
  ],
  "蒸汽火车 迅": [
    "Steam Train XUN",
    "증기열차 XUN"
  ],
  "蒸笼包气球": [
    "Steamer Bao Balloon",
    "찐빵 풍선"
  ],
  "蓝企鹅气球": [
    "Blue Penguin Balloon",
    "푸른펭귄 풍선"
  ],
  "蓝晶龙": [
    "Blue Crystal Dragon",
    "블루 크리스탈 드래곤"
  ],
  "蓝玉箱": [
    "Sapphire Box",
    "사파이어 상자"
  ],
  "蓝石": [
    "Blue Stone",
    "블루스톤"
  ],
  "蓝翎 SR-R": [
    "Lan Ling SR-R",
    "란링 SR-R"
  ],
  "蓝翎SR": [
    "Lan Ling SR",
    "란링 SR"
  ],
  "蓝翎宝石": [
    "Sapphire Gem",
    "사파이어 보석"
  ],
  "蓝色RP礼盒": [
    "Blue RP gift box",
    "블루 RP 선물상자"
  ],
  "蓝色“跑”宝石": [
    "Blue \"Run\" Gem",
    "파란색 \"런\" 보석"
  ],
  "蓝色传感器": [
    "Blue Sensor",
    "블루 센서"
  ],
  "蓝色像素翅膀炫光": [
    "Blue Pixel Wings Aura",
    "블루 픽셀 날개 오라"
  ],
  "蓝色兔耳头饰": [
    "Blue Rabbit Ears Headband",
    "푸른 토끼 귀 머리띠"
  ],
  "蓝色冲浪板气球": [
    "Blue Surfboard Balloon",
    "블루서프보드 풍선"
  ],
  "蓝色加速器": [
    "Blue Accelerator",
    "블루 액셀러레이터"
  ],
  "蓝色加速部件": [
    "Blue Acceleration Parts",
    "파란색 가속 부품"
  ],
  "蓝色十字方向盘": [
    "Blue Cross Steering Wheel",
    "블루 크로스 핸들"
  ],
  "蓝色升级礼盒": [
    "Blue upgrade gift box",
    "블루 업그레이드 선물 상자"
  ],
  "蓝色升级箱": [
    "Blue Upgrade Box",
    "블루 업그레이드 상자"
  ],
  "蓝色变速箱": [
    "Blue gearbox",
    "파란색 기어박스"
  ],
  "蓝色喷漆": [
    "Blue Paint",
    "블루 페인트"
  ],
  "蓝色威龙 迅": [
    "Blue Veyron XUN",
    "블루 베이론 XUN"
  ],
  "蓝色安全轮胎": [
    "Blue safety tires",
    "파란색 안전 타이어"
  ],
  "蓝色宝宝": [
    "Blue Bazzi",
    "블루배찌"
  ],
  "蓝色小福猪": [
    "Blue Little Lucky Pig",
    "푸른 꼬마 행운돼지"
  ],
  "蓝色尾灯": [
    "Blue tail light",
    "파란색 후미등"
  ],
  "蓝色幸运手套": [
    "Blue Lucky Gloves",
    "파란색 행운의 장갑"
  ],
  "蓝色心型气球": [
    "Blue Heart Balloon",
    "파란색 하트 모양의 풍선"
  ],
  "蓝色手套礼盒": [
    "Blue Gloves Gift Box",
    "파란색 장갑 선물 상자"
  ],
  "蓝色手指气球": [
    "Blue Finger Balloon",
    "파란손가락 풍선"
  ],
  "蓝色星星": [
    "Blue Star",
    "블루스타"
  ],
  "蓝色星星锤": [
    "Blue Star Hammer",
    "블루 스타 해머"
  ],
  "蓝色染色剂": [
    "Blue Dye",
    "블루 염색약"
  ],
  "蓝色水气球": [
    "Blue Water Balloon",
    "블루워터 풍선"
  ],
  "蓝色油泵": [
    "Blue Oil Pump",
    "블루 오일 펌프"
  ],
  "蓝色浪潮": [
    "Blue Wave",
    "블루 웨이브"
  ],
  "蓝色海盗船长": [
    "Blue Captain Lodumani",
    "블루 로두마니 선장"
  ],
  "蓝色礼盒": [
    "Blue gift box",
    "파란색 선물 상자"
  ],
  "蓝色神秘撞木": [
    "Blue Mysterious Wood Hit",
    "푸른 신비한 나무 히트"
  ],
  "蓝色神钟": [
    "Blue Divine Bell",
    "블루 디바인 벨"
  ],
  "蓝色福袋": [
    "Blue Lucky Bag",
    "파란색 복주머니"
  ],
  "蓝色积木护目镜": [
    "Blue Building Block Goggles",
    "파란색 빌딩 블록 고글"
  ],
  "蓝色积木棉花糖 迅": [
    "Blue building blocks Cotton XUN",
    "블루 빌딩 블록 Cotton XUN"
  ],
  "蓝色积木气球": [
    "Blue Building Block Balloon",
    "파란색 블럭 풍선"
  ],
  "蓝色积木炫光": [
    "Blue building blocks Aura",
    "블루 빌딩 블록 오라"
  ],
  "蓝色积木玩具车宠物": [
    "Blue building blocks toy car pet",
    "파란색 빌딩 블록 장난감 자동차 애완동물"
  ],
  "蓝色章鱼": [
    "Blue Octopus",
    "푸른 문어"
  ],
  "蓝色糖果气球": [
    "Blue Candy Balloon",
    "블루캔디 풍선"
  ],
  "蓝色聚能环": [
    "Blue Energy Ring",
    "블루 에너지 링"
  ],
  "蓝色蝴蝶结欢迎箱": [
    "Blue Bow Welcome Box",
    "블루보우 웰컴박스"
  ],
  "蓝色购物车 9": [
    "Blue Shopping Cart 9",
    "파란색 장바구니 9"
  ],
  "蓝色越野轮胎": [
    "Blue Off-Road Tires",
    "블루 오프로드 타이어"
  ],
  "蓝色跑鞋车 Z7": [
    "Blue running shoe car Z7",
    "파란색 운동화 자동차 Z7"
  ],
  "蓝色跑鞋车PRO": [
    "Blue Running Shoe Car PRO",
    "블루 러닝화 카 PRO"
  ],
  "蓝色迪斯欧德气球": [
    "Blue Disorder Balloon",
    "블루디스오더 풍선"
  ],
  "蓝色迷你雯雯": [
    "Blue Mini Wenwen",
    "블루 미니 원원"
  ],
  "蓝色部件箱": [
    "Blue Parts Box",
    "파란색 부품 상자"
  ],
  "蓝色问号气球": [
    "Blue Question Mark Balloon",
    "파란색 물음표 풍선"
  ],
  "蓝色雄鹰": [
    "Blue Eagle",
    "블루이글"
  ],
  "蓝色雯雯梳妆盒": [
    "Blue Wenwen Dressing Box",
    "블루 원원 드레싱 박스"
  ],
  "蓝色音符宝石": [
    "Blue Note Gem",
    "블루 노트 젬"
  ],
  "蓝色飞碟 9": [
    "Blue Flying Saucer 9",
    "파란 비행접시 9"
  ],
  "蓝色饼干 9": [
    "Blue Cookie 9",
    "블루 쿠키 9"
  ],
  "蓝色马桶车 X气球": [
    "Blue toilet cart X Balloon",
    "파란 변기카트 X 풍선"
  ],
  "蓝色魅力护目镜": [
    "Blue Charm Goggles",
    "블루 참 고글"
  ],
  "蓝色魔法饼干": [
    "Blue Magic Cookies",
    "블루 매직 쿠키"
  ],
  "蓝蓝": [
    "Marid",
    "마리드"
  ],
  "蓝蓝SR": [
    "Marid SR",
    "마리드SR"
  ],
  "蓝蓝卡丁车": [
    "Marid Kart",
    "마리드카트"
  ],
  "蓝蓝气球": [
    "Marid Balloon",
    "마리드 풍선"
  ],
  "蓝蓝爱心气球": [
    "Marid Heart Balloon",
    "마리드 하트 풍선"
  ],
  "蓝蓝狐狸装": [
    "Marid Fox Outfit",
    "마리드여우 의상"
  ],
  "蓝蓝的幸运宝石": [
    "Marid’s Lucky Gem",
    "마리드의 행운의 보석"
  ],
  "蓝蓝的幸运宝石气球": [
    "Marid’s Lucky Gem Balloon",
    "마리드의 행운의 보석 풍선"
  ],
  "蓝蓝粉色喷漆": [
    "Marid Pink Paint",
    "마리드핑크 페인트"
  ],
  "蓝蓝粉色染色剂": [
    "Marid Pink Dye",
    "마리드핑크 염색약"
  ],
  "蓝蓝茶杯": [
    "Marid Tea Cup",
    "마리드티컵"
  ],
  "蓝蓝计划 迅": [
    "Marid Project XUN",
    "마리드 프로젝트 XUN"
  ],
  "蓝蓝车牌": [
    "Marid license plate",
    "마리드 번호판"
  ],
  "蓝蝶护目镜": [
    "Blue Butterfly Goggles",
    "푸른나비 고글"
  ],
  "蓝蝶炫光": [
    "Blue Butterfly Aura",
    "푸른나비 오라"
  ],
  "蓝魔": [
    "Blue Devils",
    "푸른 악마"
  ],
  "蓝龙护目镜": [
    "Blue Dragon Goggles",
    "청룡 고글"
  ],
  "蓝龙王护目镜": [
    "Blue Dragon King Goggles",
    "청룡왕 고글"
  ],
  "蓝龙王气球": [
    "Blue Dragon King Balloon",
    "청룡왕 풍선"
  ],
  "蔬菜篮气球": [
    "Vegetable Basket Balloon",
    "야채바구니 풍선"
  ],
  "蔷薇骑士SR": [
    "Rose Knight SR",
    "로즈기사SR"
  ],
  "蕾娅": [
    "Lea",
    "리아"
  ],
  "蕾蕾幼儿园气球": [
    "Leilei Kindergarten Balloon",
    "레일레이 유치원 풍선"
  ],
  "蕾蕾幼儿园装": [
    "Leilei Kindergarten Outfit",
    "Leilei 유치원 복장"
  ],
  "蘑菇头饰": [
    "Mushroom Headband",
    "버섯 머리띠"
  ],
  "蘑菇手杖": [
    "Mushroom Cane",
    "버섯 지팡이"
  ],
  "蘑菇气球": [
    "Mushroom Balloon",
    "버섯 풍선"
  ],
  "虎侍郎": [
    "Tiger Minister",
    "호랑이 장관"
  ],
  "虎啸 V1": [
    "Tiger Roar V1",
    "호랑이 포효 V1"
  ],
  "虎啸 V1卡片": [
    "Tiger Roar V1 Card",
    "호랑이 포효 V1 카드"
  ],
  "虎啸朱黄色喷漆": [
    "Tiger Roar Vermilion Paint",
    "호랑이 포효하는 주홍 페인트"
  ],
  "虎啸朱黄色染色剂": [
    "Tiger Roar Vermilion Dye",
    "호랑이 포효 주황 염색약"
  ],
  "虎王头饰": [
    "Tiger King Headband",
    "Tiger King 머리띠"
  ],
  "虎王气球": [
    "Tiger King Balloon",
    "호랑이 풍선"
  ],
  "虎纹印迹": [
    "Tiger Skid Mark",
    "호랑이 스트라이프 마크"
  ],
  "蛋白石盒": [
    "Opal Box",
    "오팔 상자"
  ],
  "蛋白粉箱": [
    "Protein powder box",
    "단백질 파우더 상자"
  ],
  "蛋黄月饼气球": [
    "Egg Yolk Mooncake Balloon",
    "계란 노른자 월병 풍선"
  ],
  "蛋黄炫光": [
    "Egg Yolk Aura",
    "계란 노른자 오라"
  ],
  "蜂巢碎片": [
    "Hive Fragment",
    "하이브 조각"
  ],
  "蜜罐宝石": [
    "Honey Pot Gem",
    "허니팟 보석"
  ],
  "蜜蜂头饰": [
    "Bee Headband",
    "bee 머리띠"
  ],
  "蜜蜂气球": [
    "Bee Balloon",
    "벌 풍선"
  ],
  "蜜蜂车 迅": [
    "Bee Car XUN",
    "비 카 XUN"
  ],
  "蜜蜂车SR": [
    "Bee Car SR",
    "비카 SR"
  ],
  "蜜蜂车牌": [
    "Bee license plate",
    "벌 번호판"
  ],
  "蜻蜓手杖": [
    "Dragonfly Cane",
    "잠자리 지팡이"
  ],
  "蝙蝠头饰": [
    "Bat Headband",
    "bat 머리띠"
  ],
  "蝙蝠气球": [
    "Bat Balloon",
    "박쥐 풍선"
  ],
  "蝙蝠镜": [
    "Bat Mirror",
    "박쥐 거울"
  ],
  "蝙蝠魔杖": [
    "Bat Wand",
    "박쥐 지팡이"
  ],
  "蝴蝶头饰": [
    "Butterfly Headband",
    "나비 머리띠"
  ],
  "蝴蝶宝石": [
    "Butterfly Gem",
    "나비 보석"
  ],
  "蝴蝶手杖": [
    "Butterfly Cane",
    "나비 지팡이"
  ],
  "蝴蝶护目镜": [
    "Butterfly Goggles",
    "나비 고글"
  ],
  "蝴蝶气球": [
    "Butterfly Balloon",
    "나비 풍선"
  ],
  "螃蟹 HT+": [
    "Crab HT+",
    "게 HT+"
  ],
  "螃蟹车牌": [
    "Crab License Plate",
    "게 번호판"
  ],
  "螺丝刀头饰": [
    "Screwdriver Headband",
    "드라이버 머리띠"
  ],
  "螺丝刀手杖": [
    "Screwdriver Cane",
    "드라이버 지팡이"
  ],
  "螺旋桨气球": [
    "Propeller Balloon",
    "프로펠러 풍선"
  ],
  "螺栓气球": [
    "Bolt Balloon",
    "볼트 풍선"
  ],
  "蟹钳头饰": [
    "Crab Claws Headband",
    "게 집게 머리띠"
  ],
  "行尸走肉气球": [
    "The Walking Dead Balloon",
    "워킹데드 풍선"
  ],
  "行驶里程卡": [
    "Mileage Card",
    "마일리지 카드"
  ],
  "补偿礼盒": [
    "Compensation Gift Box",
    "보상 선물 상자"
  ],
  "袋鼠气球": [
    "Kangaroo Balloon",
    "캥거루 풍선"
  ],
  "被子宝石": [
    "Quilt Gems",
    "퀼트 보석"
  ],
  "裁判宝宝 X": [
    "Referee Bazzi X",
    "심판 배찌 X"
  ],
  "裁判宝宝 test": [
    "Referee Bazzi test",
    "심판 배찌 테스트"
  ],
  "装企鹅的宝宝": [
    "Bazzi pretending to be a penguin",
    "펭귄 흉내를 내는 배찌"
  ],
  "装备道具齿轮": [
    "Equipment prop gear",
    "기어 소품 기어"
  ],
  "装饰道具齿轮": [
    "Decoration prop gear",
    "장식 소품 기어"
  ],
  "褐纹护目镜": [
    "Brown Goggles",
    "갈색줄 고글"
  ],
  "褐羽鸳鸯 Z7": [
    "Brown feathered mandarin duck Z7",
    "갈색 깃털 원앙 Z7"
  ],
  "褐色地球": [
    "Brown Earth",
    "갈색 지구"
  ],
  "西安宝石": [
    "Xi’an Gem",
    "시안 보석"
  ],
  "西游悟空": [
    "Journey to the West Wukong",
    "서오공으로의 여행"
  ],
  "西游记金卡": [
    "Journey to the West Gold Card",
    "서유기 골드카드"
  ],
  "西游记铜卡": [
    "Journey to the West Bronze Card",
    "서유기 브론즈 카드"
  ],
  "西游记银卡": [
    "Journey to the West Silver Card",
    "서유기 실버 카드"
  ],
  "西瓜糖果手杖": [
    "Watermelon Candy Cane",
    "수박사탕 지팡이"
  ],
  "西藏888车牌": [
    "Tibet 888 license plate",
    "티베트 888 번호판"
  ],
  "西门吉米": [
    "Ximen Mobi",
    "시먼 모비"
  ],
  "西门吉米气球": [
    "Ximen Mobi Balloon",
    "시먼 모비 풍선"
  ],
  "角色兑换券": [
    "Character Voucher",
    "캐릭터 이용권"
  ],
  "角色大礼包": [
    "Character Gift Pack",
    "캐릭터 선물 팩"
  ],
  "角色宝石-关羽": [
    "Character Gem-Guan Yu",
    "캐릭터 보석관우"
  ],
  "角色幸运卡": [
    "Character Lucky Card",
    "캐릭터 행운카드"
  ],
  "角色无限券": [
    "Unlimited character coupons",
    "캐릭터 무제한 쿠폰"
  ],
  "角色服饰自选券": [
    "Character costume coupon",
    "캐릭터 의상 쿠폰"
  ],
  "角色齿轮": [
    "Character Gear",
    "캐릭터 기어"
  ],
  "角色齿轮气球": [
    "Character Gear Balloon",
    "캐릭터 기어 풍선"
  ],
  "警察头饰": [
    "Police Headband",
    "경찰 머리띠"
  ],
  "警棍": [
    "Baton",
    "바통"
  ],
  "记事本气球": [
    "Notepad Balloon",
    "메모장 풍선"
  ],
  "许愿宝石": [
    "Wish Gem",
    "소원 보석"
  ],
  "诛仙四剑 迅": [
    "Four Immortal-Slaying Swords XUN",
    "주선사검 XUN"
  ],
  "调皮火鸡头饰": [
    "Naughty Turkey Headband",
    "Naughty Turkey 머리띠"
  ],
  "调皮火鸡宠物": [
    "Naughty Turkey Pet",
    "장난꾸러기 칠면조 애완동물"
  ],
  "调皮火鸡手杖": [
    "Naughty Turkey Cane",
    "장난꾸러기 칠면조 지팡이"
  ],
  "调皮火鸡气球": [
    "Naughty Turkey Balloon",
    "장난꾸러기 칠면조 풍선"
  ],
  "调皮的龙龙 V1": [
    "Naughty Dragon V1",
    "너티 드래곤 V1"
  ],
  "豆沙月饼气球": [
    "Bean Paste Mooncake Balloon",
    "된장 월병 풍선"
  ],
  "豆腐模具盒": [
    "Tofu mold box",
    "두부 성형 상자"
  ],
  "豆芽花头饰": [
    "Bean Sprout Headband",
    "콩나물 꽃 머리띠"
  ],
  "豪华浇水壶": [
    "Luxury Watering Kettle",
    "고급 물주전자"
  ],
  "豪华粉红喷漆": [
    "Luxury Pink Paint",
    "럭셔리 핑크 페인트"
  ],
  "豪华粉红染色剂": [
    "Luxury Pink Dye",
    "럭셔리 핑크 염색약"
  ],
  "豪华红包": [
    "Luxury red envelope",
    "고급 빨간 봉투"
  ],
  "豪华补给齿轮": [
    "Deluxe Supply Gear",
    "디럭스 보급 기어"
  ],
  "豪华通行证": [
    "Luxury Pass",
    "프리미엄 패스"
  ],
  "豪华邮轮头饰": [
    "Luxury Cruise Headband",
    "호화 유람선 머리띠"
  ],
  "豪华马桶车 V1": [
    "Luxury toilet cart V1",
    "고급 화장실 카트 V1"
  ],
  "豪华马桶车 V1卡片": [
    "Luxury toilet cart V1 card",
    "고급 화장실 카트 V1 카드"
  ],
  "豪华齿轮": [
    "Luxury Gear",
    "럭셔리 기어"
  ],
  "豪杰尼欧": [
    "Hero Neo",
    "히어로 네오"
  ],
  "豹纹墨镜": [
    "Leopard print sunglasses",
    "레오파드 프린트 선글라스"
  ],
  "豹纹护目镜": [
    "Leopard Print Goggles",
    "호피무늬 고글"
  ],
  "贝尔法斯特鳗鱼": [
    "Belfast Eel",
    "벨파스트 장어"
  ],
  "贝斯特 X": [
    "Best X",
    "베스트 X"
  ],
  "贝洛": [
    "Bello",
    "벨로"
  ],
  "贝洛气球": [
    "Bello Balloon",
    "벨로 풍선"
  ],
  "贝洛的粉色喷漆": [
    "Belo Pink Paint",
    "벨로의 분홍 페인트"
  ],
  "贝洛的粉色染色剂": [
    "Bello’s Pink Dye",
    "벨로의 분홍 염색약"
  ],
  "贝雷帽头饰": [
    "Beret Headband",
    "베레모 머리띠"
  ],
  "财神爷关羽": [
    "Guan Yu, the God of Wealth",
    "부신관우"
  ],
  "财神爷头饰": [
    "God of Wealth Headband",
    "재물의 신 머리띠"
  ],
  "货拉拉 迅": [
    "Lalamove XUN",
    "라라무브 XUN"
  ],
  "货拉拉气球": [
    "Lalamove Balloon",
    "라라무브 풍선"
  ],
  "贵妃头饰": [
    "Concubine Headband",
    "귀족후궁"
  ],
  "贵州888车牌": [
    "Guizhou 888 license plate",
    "구이저우 888 번호판"
  ],
  "贵族丫丫 Z7": [
    "Noble Yaya Z7",
    "노블 야야 Z7"
  ],
  "贵族丫丫 Z7-R": [
    "Noble Yaya Z7-R",
    "노블 야야 Z7-R"
  ],
  "贵族福猪": [
    "Noble Lucky Pig",
    "고귀한 행운돼지"
  ],
  "贵族蓝蓝": [
    "Noble Marid",
    "노블 마리드"
  ],
  "贵族鸡 Z7+": [
    "Noble Chicken Z7+",
    "노블 치킨 Z7+"
  ],
  "贺岁版雯雯": [
    "Lunar New Year Edition Wenwen",
    "설날 에디션원원"
  ],
  "赏金猎人权杖": [
    "Bounty Hunter Scepter",
    "현상금 사냥꾼 홀"
  ],
  "赛博狂兽 V1": [
    "Cyber Beast V1",
    "사이버비스트 V1"
  ],
  "赛博银翼 V1": [
    "Cyber Silver Wings V1",
    "사이버 실버 윙즈 V1"
  ],
  "赛季通行证礼包7折券": [
    "Season Pass Gift Pack 30% Off Coupon",
    "시즌패스 선물팩 30% 할인 쿠폰"
  ],
  "赛季通行证礼盒": [
    "Season Pass Gift Box",
    "시즌패스 선물상자"
  ],
  "赛车女郎茜茜": [
    "Racing Girl Cici",
    "레이싱걸시시"
  ],
  "赛车女郎雯雯": [
    "Racing Girl Wenwen",
    "레이싱걸원원"
  ],
  "赛车女郎黑妞": [
    "Racing Girl Dizni",
    "Racing Girl디지니"
  ],
  "赛道奖牌箱": [
    "Track Medal Box",
    "트랙 메달 상자"
  ],
  "赛道奖牌综合箱": [
    "Track Medal Comprehensive Box",
    "트랙메달 종합박스"
  ],
  "赛道高手气球": [
    "Track Master Balloon",
    "트랙 마스터 풍선"
  ],
  "赤兔 Z7": [
    "Chitu Z7",
    "치투 Z7"
  ],
  "赤兔 迅": [
    "Red Rabbit XUN",
    "붉은 토끼 XUN"
  ],
  "赤兔Z7无限券": [
    "Chitu Z7 unlimited coupons",
    "Chitu Z7 무제한 쿠폰"
  ],
  "赤兔尖锋 迅": [
    "Red Rabbit Saber XUN",
    "빨간 토끼세이버 XUN"
  ],
  "赤兔车手栏背景": [
    "Red Rabbit Rider Slot Background",
    "빨간 토끼의 움직임 배경"
  ],
  "赤兔马气球": [
    "Red Rabbit Horse Balloon",
    "빨간 토끼 말 풍선"
  ],
  "赤炎威龙 V1": [
    "Red Flame Weilong V1",
    "홍염 웨이롱 V1"
  ],
  "赤炎威龙 迅": [
    "Red Flame Weilong XUN",
    "홍염 위룡 XUN"
  ],
  "赤焰筋斗云 9": [
    "Red Flame Somersault Cloud 9",
    "붉은 불꽃 공중제비 구름 9"
  ],
  "赤红箱": [
    "Red Box",
    "빨간색 상자"
  ],
  "赤虎 HT+": [
    "Red Tiger HT+",
    "레드 타이거 HT+"
  ],
  "赤马气球": [
    "Red Horse Balloon",
    "붉은 말 풍선"
  ],
  "赫凯特": [
    "Hecate",
    "헤카테"
  ],
  "赫凯特手杖": [
    "Hecate Cane",
    "헤카테 지팡이"
  ],
  "赫凯特气球": [
    "Hecate Balloon",
    "헤카테 풍선"
  ],
  "赫凯特紫红色喷漆": [
    "Hecate Fuchsia Paint",
    "헤카테보라색 페인트"
  ],
  "赫凯特紫红色染色剂": [
    "Hecate Fuchsia Dye",
    "헤카테 자홍 염색약"
  ],
  "赫拉克勒斯": [
    "Heracles",
    "헤라클레스"
  ],
  "走你航母 Z7+": [
    "Let’s go to your aircraft carrier Z7+",
    "항공모함 Z7+로 가자"
  ],
  "超凡竞速齿轮": [
    "Super Racing Gear",
    "슈퍼 레이싱 기어"
  ],
  "超凡道具齿轮": [
    "Extraordinary Prop Gear",
    "특별한 소품 기어"
  ],
  "超市兑换券": [
    "Supermarket exchange coupon",
    "슈퍼마켓 교환쿠폰"
  ],
  "超市售货员宝宝": [
    "Supermarket Salesperson Bazzi",
    "슈퍼마켓 판매원 배찌"
  ],
  "超市精灵": [
    "Supermarket Elf",
    "슈퍼마켓 엘프"
  ],
  "超幸运礼盒": [
    "Super Lucky Gift Box",
    "슈퍼 럭키 선물 상자"
  ],
  "超短铅笔头饰": [
    "Extra Short Pencil Headband",
    "아주 짧은 연필 머리띠"
  ],
  "超级冶炼宝石": [
    "Super Smelted Gem",
    "초제련 보석"
  ],
  "超级冶炼箱": [
    "Super Smelting Box",
    "슈퍼 제련 상자"
  ],
  "超级南瓜车 Z7": [
    "Super Pumpkin Car Z7",
    "슈퍼 호박 자동차 Z7"
  ],
  "超级周宝石": [
    "Super Week Gem",
    "슈퍼위크 보석"
  ],
  "超级房主卡": [
    "Super Home Owner Card",
    "슈퍼홈 오너 카드"
  ],
  "超级水枪手杖": [
    "Super Water Gun Cane",
    "슈퍼 물총 지팡이"
  ],
  "超级海星护目镜": [
    "Super Starfish Goggles",
    "슈퍼 불가사리 고글"
  ],
  "超级索尼克": [
    "Super Sonic",
    "슈퍼 소닉"
  ],
  "超级索尼克 V1": [
    "Super Sonic V1",
    "슈퍼 소닉 V1"
  ],
  "超级索尼克 더미": [
    "Super Sonic Dummy",
    "슈퍼 소닉 더미"
  ],
  "超级索尼克盒": [
    "Super Sonic Box",
    "슈퍼 소닉 상자"
  ],
  "超负荷稀有部件 迅": [
    "Overload rare parts XUN",
    "희귀 부품 과부하 XUN"
  ],
  "超负荷高级部件 迅": [
    "Overloaded Advanced Components XUN",
    "오버로드된 고급 구성요소 XUN"
  ],
  "超迷你踏板车": [
    "Super mini scooter",
    "슈퍼 미니 스쿠터"
  ],
  "超迷你踏板车 Z7": [
    "Super Mini Scooter Z7",
    "슈퍼 미니 스쿠터 Z7"
  ],
  "超迷你踏板车 Z7-R": [
    "Super mini scooter Z7-R",
    "슈퍼 미니 스쿠터 Z7-R"
  ],
  "越挫越勇气球": [
    "Balloon becomes more courageous with every setback.",
    "좌절할수록 더 용감해지는 풍선"
  ],
  "足球 X": [
    "Football X",
    "풋볼X"
  ],
  "足球场小屋背景": [
    "Football Stadium Room Background",
    "축구경기장마이룸 배경"
  ],
  "足球应援头饰": [
    "Football Support Headband",
    "축구지원 머리띠"
  ],
  "足球气球": [
    "Football Balloon",
    "축구 풍선"
  ],
  "足球礼盒": [
    "Football Gift Box",
    "축구 선물 상자"
  ],
  "足球鞋头饰": [
    "Football Shoes Headband",
    "축구화 머리띠"
  ],
  "足球鞋气球": [
    "Football Shoes Balloon",
    "축구화 풍선"
  ],
  "跆拳道服饰": [
    "Taekwondo Clothing",
    "태권도복"
  ],
  "跑": [
    "Run",
    "달려"
  ],
  "跑宝石（紫色）": [
    "Running Gem (Purple)",
    "런닝젬(보라색)"
  ],
  "跑宝石（蓝色）": [
    "Running Gem (Blue)",
    "런닝젬(블루)"
  ],
  "跑跑卡丁车X冒险岛气球": [
    "Kart X Adventure Island Balloon",
    "런파오카트X 메이플스토리 풍선"
  ],
  "跑跑卡丁车X洛奇气球": [
    "Run Kart X Rocky Balloon",
    "런파오카트XRocky 풍선"
  ],
  "跑跑卡丁车X超级索尼克气球": [
    "Kart Rider X Super Sonic Balloon",
    "카트라이더 X 슈퍼 소닉 풍선"
  ],
  "跑跑卡丁车文字箱": [
    "Paopa Kart text box",
    "파오파오카트 텍스트 상자"
  ],
  "跑跑宝石": [
    "Running gem",
    "러닝젬"
  ],
  "跑跑菌": [
    "Paopao bacteria",
    "파오파오박테리아"
  ],
  "跑跑蜜罐": [
    "Paopao honeypot",
    "파오파오 허니팟"
  ],
  "跑跑通行证箱": [
    "Paopao Pass Box",
    "파오파오 패스박스"
  ],
  "跑鞋车 Z7": [
    "Running Shoe Car Z7",
    "런닝슈카 Z7"
  ],
  "跑鞋车PRO": [
    "Running Shoe Car PRO",
    "런닝화카 PRO"
  ],
  "跑鞋车SR": [
    "Running Shoe Car SR",
    "런닝화카 SR"
  ],
  "路亚头饰": [
    "Lure Headband",
    "루어 머리띠"
  ],
  "路西": [
    "Lucy",
    "루시"
  ],
  "路西德": [
    "Lucid",
    "루시드"
  ],
  "路西德气球": [
    "Lucid Balloon",
    "루시드 풍선"
  ],
  "路西德蝴蝶翼": [
    "Lucid Butterfly Wings",
    "루시드나비 날개"
  ],
  "路障气球": [
    "Roadblock Balloon",
    "로드블럭 풍선"
  ],
  "车": [
    "Car",
    "자동차"
  ],
  "车体宝石": [
    "Car body gem",
    "자동차 차체 보석"
  ],
  "车手关羽": [
    "Rider Guan Yu",
    "라이더관우"
  ],
  "车手车辆卡片": [
    "Rider Vehicle Card",
    "승객 차량 카드"
  ],
  "车手钥匙": [
    "Rider Key",
    "라이더 키"
  ],
  "车灯宝石": [
    "Car Light Gem",
    "자동차 라이트 젬"
  ],
  "车牌编辑卡": [
    "License Plate Editing Card",
    "번호판 편집 카드"
  ],
  "车神勋章": [
    "Car God Medal",
    "자동차신메달"
  ],
  "车神的宝箱": [
    "The Car God’s Treasure Chest",
    "자동차신의 보물상자"
  ],
  "车辆收藏家箱": [
    "Vehicle Collector Box",
    "차량 수집 상자"
  ],
  "车辆收藏家箱Ⅱ": [
    "Vehicle Collector Box II",
    "차량 수집가 상자 II"
  ],
  "车辆收藏家箱Ⅲ": [
    "Vehicle Collector Box III",
    "차량 수집가 상자 III"
  ],
  "车辆收藏家箱Ⅳ": [
    "Vehicle Collector Box IV",
    "차량 수집가 상자 IV"
  ],
  "车辆收藏胶囊": [
    "Vehicle Collection Capsule",
    "차량 수집 캡슐"
  ],
  "车辆无限券": [
    "Unlimited vehicle coupons",
    "차량 무제한 쿠폰"
  ],
  "车辆神秘礼盒": [
    "Vehicle Mystery Gift Box",
    "차량 미스터리 선물 상자"
  ],
  "车辆补给箱": [
    "Vehicle Supply Box",
    "차량 보급 상자"
  ],
  "车辆随机兑换券": [
    "Vehicle random exchange coupon",
    "차량 랜덤 교환권"
  ],
  "车队升级卡": [
    "Fleet Upgrade Card",
    "함대 업그레이드 카드"
  ],
  "车队大师杯气球": [
    "Team Masters Cup Balloon",
    "팀마스터즈컵 풍선"
  ],
  "车队宣言气球": [
    "Team Declaration Balloon",
    "팀 선언 풍선"
  ],
  "车队战头饰": [
    "Convoy Battle Headband",
    "Convoy Battle 머리띠"
  ],
  "车队战车牌": [
    "Team combat license plate",
    "팀 전투 번호판"
  ],
  "车队标志更换卡": [
    "Fleet Logo Replacement Card",
    "Fleet 로고 교체 카드"
  ],
  "车队金牌气球": [
    "Team Gold Medal Balloon",
    "팀 금메달 풍선"
  ],
  "车队铜牌气球": [
    "Team Bronze Medal Balloon",
    "팀 동메달 풍선"
  ],
  "车队银牌气球": [
    "Team Silver Medal Balloon",
    "팀 은메달 풍선"
  ],
  "转笔刀气球": [
    "Pencil Sharpener Balloon",
    "연필깎이 풍선"
  ],
  "轮胎宝石": [
    "Tire Gem",
    "타이어 보석"
  ],
  "轰炸机 V1": [
    "Bomber V1",
    "폭격기 V1"
  ],
  "轰炸机 X": [
    "Bomber X",
    "폭격기 X"
  ],
  "轰炸机 Z7+": [
    "Bomber Z7+",
    "바머 Z7+"
  ],
  "轰炸机 Z7+引擎": [
    "Bomber Z7+ Engine",
    "바머 Z7+ 엔진"
  ],
  "轰炸机 Z7+机架": [
    "Bomber Z7+ Rack",
    "Bomber Z7+ 랙"
  ],
  "轰炸机 Z7+翅膀": [
    "Bomber Z7+ Wings",
    "바머 Z7+ 날개"
  ],
  "轰炸机 Z7+螺旋桨": [
    "Bomber Z7+ Propeller",
    "바머 Z7+ 프로펠러"
  ],
  "辉光羽毛护目镜": [
    "Glow Feather Goggles",
    "글로우 페더 고글"
  ],
  "辕飞佐助": [
    "Yuanfei Sasuke",
    "위안페이 사스케"
  ],
  "辞旧迎新无限券": [
    "Unlimited coupons to bid farewell to the old and welcome the new",
    "옛 것에 작별을 고하고 새 것을 환영할 수 있는 무제한 쿠폰"
  ],
  "辽宁888车牌": [
    "Liaoning 888 license plate",
    "랴오닝 888 번호판"
  ],
  "达人秀气球": [
    "Talent Show Balloon",
    "장기자랑 풍선"
  ],
  "达人钥匙": [
    "Master Key",
    "아이템 마이스터 키"
  ],
  "达兹": [
    "Daz",
    "다즈"
  ],
  "达兹气球": [
    "Daz Balloon",
    "다즈 풍선"
  ],
  "达兹炫光": [
    "Daz Aura",
    "다즈 오라"
  ],
  "达兹红色喷漆": [
    "Daz Red Paint",
    "다즈 레드 페인트"
  ],
  "达兹红色染色剂": [
    "Daz Red Dye",
    "Daz Red 염색약"
  ],
  "迅 20周年黄金加速器特效": [
    "XUN 20th Anniversary Gold Booster Effect",
    "XUN 20주년 골드 부스터 효과"
  ],
  "迅 光明爆烈加速器特效": [
    "XUN Bright Burst Booster Effect",
    "XUN Guangming버스트부스터 효과"
  ],
  "迅 冰河车灯部件": [
    "XUN Glacier Headlight Part",
    "XUN Glacier 라이트 부품"
  ],
  "迅 冰蓝色车灯部件": [
    "XUN Ice Blue Headlight Part",
    "XUN 아이스 블루 라이트 부품"
  ],
  "迅 创世闪光加速器特效": [
    "XUN Creation Flash Booster Effect",
    "XUN Creation 플래시부스터 효과"
  ],
  "迅 圣诞加速器特效": [
    "XUN Christmas Booster Effect",
    "XUN 크리스마스 부스터 효과"
  ],
  "迅 夜空车膜": [
    "XUN Night Sky Wrap",
    "XUN Night Sky랩핑"
  ],
  "迅 幻彩车膜": [
    "XUN Colorful Wrap",
    "XUN 컬러풀 랩핑"
  ],
  "迅 幻海风暴加速器特效": [
    "XUN Fantasy Sea Storm Booster Effect",
    "XUN Fantasy Sea Storm부스터 효과"
  ],
  "迅 彩虹车膜": [
    "XUN Rainbow Wrap",
    "XUN 레인보우랩핑"
  ],
  "迅 新星之吻加速器特效": [
    "XUN Xingxing Kiss Booster Effect",
    "XUN Rising Star 키스 부스터 효과"
  ],
  "迅 春风绿车灯部件": [
    "XUN Spring Breeze Green Headlight Part",
    "XUN 봄바람 그린라이트 부품"
  ],
  "迅 普通 加速器 1": [
    "XUN Normal Accelerator 1",
    "XUN 일반 액셀러레이터 1"
  ],
  "迅 普通 加速器 10": [
    "XUN Normal Accelerator 10",
    "XUN 일반 액셀러레이터 10"
  ],
  "迅 普通 加速器 2": [
    "XUN Normal Accelerator 2",
    "XUN 일반 가속기 2"
  ],
  "迅 普通 加速器 3": [
    "XUN Normal Accelerator 3",
    "XUN 일반 가속기 3"
  ],
  "迅 普通 加速器 4": [
    "XUN Normal Accelerator 4",
    "XUN 일반 액셀러레이터 4"
  ],
  "迅 普通 加速器 5": [
    "XUN Normal Accelerator 5",
    "XUN 일반 액셀러레이터 5"
  ],
  "迅 普通 加速器 6": [
    "XUN Normal Accelerator 6",
    "XUN 일반 가속기 6"
  ],
  "迅 普通 加速器 7": [
    "XUN Normal Accelerator 7",
    "XUN 일반 액셀러레이터 7"
  ],
  "迅 普通 加速器 8": [
    "XUN Normal Accelerator 8",
    "XUN 일반 가속기 8"
  ],
  "迅 普通 加速器 9": [
    "XUN Normal Accelerator 9",
    "XUN 일반 가속기 9"
  ],
  "迅 普通 引擎 1": [
    "XUN Normal Engine 1",
    "XUN 일반 엔진 1"
  ],
  "迅 普通 引擎 10": [
    "XUN Normal Engine 10",
    "XUN 일반 엔진 10"
  ],
  "迅 普通 引擎 2": [
    "XUN Normal Engine 2",
    "XUN 일반 엔진 2"
  ],
  "迅 普通 引擎 3": [
    "XUN Normal Engine 3",
    "XUN 일반 엔진 3"
  ],
  "迅 普通 引擎 4": [
    "XUN Normal Engine 4",
    "XUN 일반 엔진 4"
  ],
  "迅 普通 引擎 5": [
    "XUN Normal Engine 5",
    "XUN 일반 엔진 5"
  ],
  "迅 普通 引擎 6": [
    "XUN Normal Engine 6",
    "XUN 일반 엔진 6"
  ],
  "迅 普通 引擎 7": [
    "XUN Normal Engine 7",
    "XUN 일반 엔진 7"
  ],
  "迅 普通 引擎 8": [
    "XUN Normal Engine 8",
    "XUN 일반 엔진 8"
  ],
  "迅 普通 引擎 9": [
    "XUN Normal Engine 9",
    "XUN 일반 엔진 9"
  ],
  "迅 普通 方向盘 1": [
    "XUN Normal Steering Wheel 1",
    "XUN 일반 핸들 1"
  ],
  "迅 普通 方向盘 10": [
    "XUN Normal Steering Wheel 10",
    "XUN 일반 핸들 10"
  ],
  "迅 普通 方向盘 2": [
    "XUN Normal Steering Wheel 2",
    "XUN 일반 핸들 2"
  ],
  "迅 普通 方向盘 3": [
    "XUN Normal Steering Wheel 3",
    "XUN 일반 핸들 3"
  ],
  "迅 普通 方向盘 4": [
    "XUN Normal Steering Wheel 4",
    "XUN 일반 핸들 4"
  ],
  "迅 普通 方向盘 5": [
    "XUN Normal Steering Wheel 5",
    "XUN 일반 핸들 5"
  ],
  "迅 普通 方向盘 6": [
    "XUN Normal Steering Wheel 6",
    "XUN 일반 핸들 6"
  ],
  "迅 普通 方向盘 7": [
    "XUN Normal Steering Wheel 7",
    "XUN 일반 핸들 7"
  ],
  "迅 普通 方向盘 8": [
    "XUN Normal Steering Wheel 8",
    "XUN 일반 핸들 8"
  ],
  "迅 普通 方向盘 9": [
    "XUN Normal Steering Wheel 9",
    "XUN 일반 핸들 9"
  ],
  "迅 普通 车轮 1": [
    "XUN Normal Wheel 1",
    "XUN 일반 휠 1"
  ],
  "迅 普通 车轮 10": [
    "XUN Normal Wheel 10",
    "XUN 일반 휠 10"
  ],
  "迅 普通 车轮 2": [
    "XUN Normal Wheel 2",
    "XUN 일반 휠 2"
  ],
  "迅 普通 车轮 3": [
    "XUN Normal Wheel 3",
    "XUN 일반 휠 3"
  ],
  "迅 普通 车轮 4": [
    "XUN Normal Wheel 4",
    "XUN 일반 휠 4"
  ],
  "迅 普通 车轮 5": [
    "XUN Normal Wheel 5",
    "XUN 일반 휠 5"
  ],
  "迅 普通 车轮 6": [
    "XUN Normal Wheel 6",
    "XUN 일반 휠 6"
  ],
  "迅 普通 车轮 7": [
    "XUN Normal Wheel 7",
    "XUN 일반 휠 7"
  ],
  "迅 普通 车轮 8": [
    "XUN Normal Wheel 8",
    "XUN 일반 휠 8"
  ],
  "迅 普通 车轮 9": [
    "XUN Normal Wheel 9",
    "XUN 일반 휠 9"
  ],
  "迅 暗灰车膜": [
    "XUN Dark Gray Wrap",
    "XUN Dark Grey랩핑"
  ],
  "迅 暗琥珀车膜": [
    "XUN Dark Amber Wrap",
    "XUN 다크앰버랩핑"
  ],
  "迅 极光红车膜": [
    "XUN Aurora Red Wrap",
    "XUN 오로라 레드랩핑"
  ],
  "迅 极光绿车膜": [
    "XUN Aurora Green Wrap",
    "XUN 오로라 그린랩핑"
  ],
  "迅 极冰加速器特效": [
    "XUN Jibing Booster Effect",
    "XUN Jibing부스터 효과"
  ],
  "迅 柠檬车灯部件": [
    "XUN Lemon Headlight Part",
    "XUN 레몬 라이트 부품"
  ],
  "迅 橘色车膜": [
    "XUN Orange Wrap",
    "XUN Orange랩핑"
  ],
  "迅 橙色车灯部件": [
    "XUN Orange Headlight Part",
    "XUN 오렌지 라이트 부품"
  ],
  "迅 橙色车膜": [
    "XUN Orange Wrap",
    "XUN Orange랩핑"
  ],
  "迅 气球": [
    "XUN Balloon",
    "XUN 풍선"
  ],
  "迅 泡泡流光加速器特效": [
    "XUN Bubble Streamer Booster Effect",
    "XUN Bubble Streamer부스터 효과"
  ],
  "迅 海洋车灯部件": [
    "XUN Ocean Headlight Part",
    "XUN 오션 라이트 부품"
  ],
  "迅 海洋车膜": [
    "XUN Ocean Wrap",
    "XUN Ocean랩핑"
  ],
  "迅 涂鸦加速器特效": [
    "XUN Graffiti Booster Effect",
    "XUN Graffiti부스터 효과"
  ],
  "迅 淡紫色车灯部件": [
    "XUN Lilac Headlight Part",
    "XUN 라일락 라이트 부품"
  ],
  "迅 淡紫色车膜": [
    "XUN Lilac Wrap",
    "XUN 라일락 랩핑"
  ],
  "迅 深粉色车灯部件": [
    "XUN Dark Pink Headlight Part",
    "XUN 다크핑크 라이트 부품"
  ],
  "迅 深红色车灯部件": [
    "XUN Crimson Headlight Part",
    "XUN 딥 레드 라이트 부품"
  ],
  "迅 深蓝色车灯部件": [
    "XUN Dark Blue Headlight Part",
    "XUN 진한 파란색 라이트 부품"
  ],
  "迅 深黄色车膜": [
    "XUN Dark Yellow Wrap",
    "XUN 진한 노란색 랩핑"
  ],
  "迅 源能核芯加速器特效": [
    "XUN Energy Core Booster Effect",
    "XUN Yuan Neng 코어부스터 효과"
  ],
  "迅 火焰加速器特效": [
    "XUN Flame Booster Effect",
    "XUN 불꽃부스터 효과"
  ],
  "迅 灰色车灯部件": [
    "XUN Gray Headlight Part",
    "XUN 그레이 라이트 부품"
  ],
  "迅 烈焰车膜": [
    "XUN Flame Wrap",
    "XUN Lieyan랩핑"
  ],
  "迅 烈阳闪光加速器特效": [
    "XUN Sun Flash Booster Effect",
    "XUN Sun 플래시부스터 효과"
  ],
  "迅 熔岩车膜": [
    "XUN Lava Wrap",
    "XUN Lava랩핑"
  ],
  "迅 爆竹加速器特效": [
    "XUN Firecracker Booster Effect",
    "XUN 폭죽부스터 효과"
  ],
  "迅 特殊部件特典箱": [
    "XUN Special Parts Bonus Box",
    "XUN 특수 부품 보너스 상자"
  ],
  "迅 特殊部件箱": [
    "XUN Special Parts Box",
    "XUN 특수 부품 상자"
  ],
  "迅 狂啸野兽加速器特效": [
    "XUN Howling Beast Booster Effect",
    "XUN Howling Beast부스터 효과"
  ],
  "迅 珊瑚色车灯部件": [
    "XUN Coral Headlight Part",
    "XUN 산호초 부품"
  ],
  "迅 白色车灯部件": [
    "XUN White Headlight Part",
    "XUN 화이트 라이트 부품"
  ],
  "迅 稀有 加速器 1": [
    "XUN Rare Accelerator 1",
    "XUN 희귀 가속기 1"
  ],
  "迅 稀有 加速器 10": [
    "XUN Rare Accelerator 10",
    "XUN 레어 액셀러레이터 10"
  ],
  "迅 稀有 加速器 2": [
    "XUN Rare Accelerator 2",
    "XUN 희귀 가속기 2"
  ],
  "迅 稀有 加速器 3": [
    "XUN Rare Accelerator 3",
    "XUN 희귀 가속기 3"
  ],
  "迅 稀有 加速器 4": [
    "XUN Rare Accelerator 4",
    "XUN 레어 액셀러레이터 4"
  ],
  "迅 稀有 加速器 5": [
    "XUN Rare Accelerator 5",
    "XUN 레어 액셀러레이터 5"
  ],
  "迅 稀有 加速器 6": [
    "XUN Rare Accelerator 6",
    "XUN 레어 액셀러레이터 6"
  ],
  "迅 稀有 加速器 7": [
    "XUN Rare Accelerator 7",
    "XUN 레어 액셀러레이터 7"
  ],
  "迅 稀有 加速器 8": [
    "XUN Rare Accelerator 8",
    "XUN 레어 액셀러레이터 8"
  ],
  "迅 稀有 加速器 9": [
    "XUN Rare Accelerator 9",
    "XUN 레어 액셀러레이터 9"
  ],
  "迅 稀有 引擎 1": [
    "XUN Rare Engine 1",
    "XUN 희귀 엔진 1"
  ],
  "迅 稀有 引擎 10": [
    "XUN Rare Engine 10",
    "XUN 희귀 엔진 10"
  ],
  "迅 稀有 引擎 2": [
    "XUN Rare Engine 2",
    "XUN 희귀 엔진 2"
  ],
  "迅 稀有 引擎 3": [
    "XUN Rare Engine 3",
    "XUN 희귀 엔진 3"
  ],
  "迅 稀有 引擎 4": [
    "XUN Rare Engine 4",
    "XUN 희귀 엔진 4"
  ],
  "迅 稀有 引擎 5": [
    "XUN Rare Engine 5",
    "XUN 희귀 엔진 5"
  ],
  "迅 稀有 引擎 6": [
    "XUN Rare Engine 6",
    "XUN 희귀 엔진 6"
  ],
  "迅 稀有 引擎 7": [
    "XUN Rare Engine 7",
    "XUN 희귀 엔진 7"
  ],
  "迅 稀有 引擎 8": [
    "XUN Rare Engine 8",
    "XUN 희귀 엔진 8"
  ],
  "迅 稀有 引擎 9": [
    "XUN Rare Engine 9",
    "XUN 희귀 엔진 9"
  ],
  "迅 稀有 方向盘 1": [
    "XUN Rare Steering Wheel 1",
    "XUN 희귀 스티어링 휠 1"
  ],
  "迅 稀有 方向盘 10": [
    "XUN Rare Steering Wheel 10",
    "XUN 희귀 스티어링 휠 10"
  ],
  "迅 稀有 方向盘 2": [
    "XUN Rare Steering Wheel 2",
    "XUN 희귀 스티어링 휠 2"
  ],
  "迅 稀有 方向盘 3": [
    "XUN Rare Steering Wheel 3",
    "XUN 희귀 스티어링 휠 3"
  ],
  "迅 稀有 方向盘 4": [
    "XUN Rare Steering Wheel 4",
    "XUN 희귀 스티어링 휠 4"
  ],
  "迅 稀有 方向盘 5": [
    "XUN Rare Steering Wheel 5",
    "XUN 희귀 스티어링 휠 5"
  ],
  "迅 稀有 方向盘 6": [
    "XUN Rare Steering Wheel 6",
    "XUN 희귀 스티어링 휠 6"
  ],
  "迅 稀有 方向盘 7": [
    "XUN Rare Steering Wheel 7",
    "XUN 희귀 스티어링 휠 7"
  ],
  "迅 稀有 方向盘 8": [
    "XUN Rare Steering Wheel 8",
    "XUN 희귀 스티어링 휠 8"
  ],
  "迅 稀有 方向盘 9": [
    "XUN Rare Steering Wheel 9",
    "XUN 희귀 스티어링 휠 9"
  ],
  "迅 稀有 车轮 1": [
    "XUN Rare Wheel 1",
    "XUN 희귀 휠 1"
  ],
  "迅 稀有 车轮 10": [
    "XUN Rare Wheel 10",
    "XUN 희귀 휠 10"
  ],
  "迅 稀有 车轮 2": [
    "XUN Rare Wheel 2",
    "XUN 희귀 휠 2"
  ],
  "迅 稀有 车轮 3": [
    "XUN Rare Wheel 3",
    "XUN 희귀 휠 3"
  ],
  "迅 稀有 车轮 4": [
    "XUN Rare Wheel 4",
    "XUN 희귀 휠 4"
  ],
  "迅 稀有 车轮 5": [
    "XUN Rare Wheel 5",
    "XUN 희귀 휠 5"
  ],
  "迅 稀有 车轮 6": [
    "XUN Rare Wheel 6",
    "XUN 희귀 휠 6"
  ],
  "迅 稀有 车轮 7": [
    "XUN Rare Wheel 7",
    "XUN 희귀 휠 7"
  ],
  "迅 稀有 车轮 8": [
    "XUN Rare Wheel 8",
    "XUN 희귀 휠 8"
  ],
  "迅 稀有 车轮 9": [
    "XUN Rare Wheel 9",
    "XUN 희귀 휠 9"
  ],
  "迅 稀有部件箱": [
    "XUN Rare Parts Box",
    "XUN 희귀 부품 상자"
  ],
  "迅 粉粉爱心加速器特效": [
    "XUN Pink Love Booster Effect",
    "XUN 핑크 러브 부스터 효과"
  ],
  "迅 粉色车灯部件": [
    "XUN Pink Headlight Part",
    "XUN 핑크 라이트 부품"
  ],
  "迅 精英车辆兑换券": [
    "XUN Elite Vehicle Exchange Coupon",
    "XUN 엘리트 차량 교환권"
  ],
  "迅 紫色加速器特效": [
    "XUN Purple Booster Effect",
    "XUN 보라색 부스터 효과"
  ],
  "迅 紫色车灯部件": [
    "XUN Purple Headlight Part",
    "XUN 보라색 라이트 부품"
  ],
  "迅 紫色车膜": [
    "XUN Purple Wrap",
    "XUN Purple랩핑"
  ],
  "迅 红绫绸缎加速器特效": [
    "XUN Red Satin Booster Effect",
    "XUN 레드 다마스크 새틴 부스터 효과"
  ],
  "迅 红色车灯部件": [
    "XUN Red Headlight Part",
    "XUN 레드 라이트 부품"
  ],
  "迅 绿色加速器特效": [
    "XUN Green Booster Effect",
    "XUN Green부스터 효과"
  ],
  "迅 绿色车灯部件": [
    "XUN Green Headlight Part",
    "XUN 그린 라이트 부품"
  ],
  "迅 荧光黄车灯部件": [
    "XUN Fluorescent Yellow Headlight Part",
    "XUN 형광 노란색 라이트 부품"
  ],
  "迅 葡萄色车灯部件": [
    "XUN Grape Headlight Part",
    "XUN 포도색 라이트 부품"
  ],
  "迅 蓝色积木加速器特效": [
    "XUN Blue Building Blocks Booster Effect",
    "XUN 블루 빌딩 블록 부스터 효과"
  ],
  "迅 蓝色车灯部件": [
    "XUN Blue Headlight Part",
    "XUN 블루 라이트 부품"
  ],
  "迅 薄荷烈焰加速器特效": [
    "XUN Mint Flame Booster Effect",
    "XUN Mint 플레임부스터 효과"
  ],
  "迅 虹光溢彩加速器特效": [
    "XUN Rainbow Booster Effect",
    "XUN 레인보우 라이트 부스터 효과"
  ],
  "迅 豪华车辆箱": [
    "XUN luxury vehicle box",
    "XUN 고급 차량 상자"
  ],
  "迅 车灯车膜": [
    "XUN Car Light Wrap",
    "XUN 자동차 조명랩핑"
  ],
  "迅 车辆箱": [
    "XUN vehicle box",
    "XUN 차량 상자"
  ],
  "迅 部件碎片": [
    "XUN Part Fragment",
    "XUN 파츠 조각"
  ],
  "迅 金色车灯部件": [
    "XUN Golden Headlight Part",
    "XUN 골든 라이트 부품"
  ],
  "迅 镀铬车膜": [
    "XUN Chrome Wrap",
    "XUN 크롬도금 랩핑"
  ],
  "迅 霓虹魔方加速器特效": [
    "XUN Neon Cube Booster Effect",
    "XUN 네온 큐브 부스터 효과"
  ],
  "迅 香草车灯部件": [
    "XUN Vanilla Headlight Part",
    "XUN 바닐라 라이트 부품"
  ],
  "迅 马蹄加速器特效": [
    "XUN Horseshoe Booster Effect",
    "XUN 말굽 부스터 효과"
  ],
  "迅 骑士蓄能加速器特效": [
    "XUN Knight Charge Booster Effect",
    "XUN 기사충전 부스터 효과"
  ],
  "迅 高级 加速器 1": [
    "XUN Advanced Accelerator 1",
    "XUN 고급 가속기 1"
  ],
  "迅 高级 加速器 10": [
    "XUN Advanced Accelerator 10",
    "XUN 고급 가속기 10"
  ],
  "迅 高级 加速器 2": [
    "XUN Advanced Accelerator 2",
    "XUN 고급 가속기 2"
  ],
  "迅 高级 加速器 3": [
    "XUN Advanced Accelerator 3",
    "XUN 고급 가속기 3"
  ],
  "迅 高级 加速器 4": [
    "XUN Advanced Accelerator 4",
    "XUN 고급 가속기 4"
  ],
  "迅 高级 加速器 5": [
    "XUN Advanced Accelerator 5",
    "XUN 고급 가속기 5"
  ],
  "迅 高级 加速器 6": [
    "XUN Advanced Accelerator 6",
    "XUN 고급 가속기 6"
  ],
  "迅 高级 加速器 7": [
    "XUN Advanced Accelerator 7",
    "XUN 고급 가속기 7"
  ],
  "迅 高级 加速器 8": [
    "XUN Advanced Accelerator 8",
    "XUN 고급 가속기 8"
  ],
  "迅 高级 加速器 9": [
    "XUN Advanced Accelerator 9",
    "XUN 고급 가속기 9"
  ],
  "迅 高级 引擎 1": [
    "XUN Advanced Engine 1",
    "XUN 고급 엔진 1"
  ],
  "迅 高级 引擎 10": [
    "XUN Advanced Engine 10",
    "XUN 고급 엔진 10"
  ],
  "迅 高级 引擎 2": [
    "XUN Advanced Engine 2",
    "XUN 고급 엔진 2"
  ],
  "迅 高级 引擎 3": [
    "XUN Advanced Engine 3",
    "XUN 고급 엔진 3"
  ],
  "迅 高级 引擎 4": [
    "XUN Advanced Engine 4",
    "XUN 고급 엔진 4"
  ],
  "迅 高级 引擎 5": [
    "XUN Advanced Engine 5",
    "XUN 고급 엔진 5"
  ],
  "迅 高级 引擎 6": [
    "XUN Advanced Engine 6",
    "XUN 고급 엔진 6"
  ],
  "迅 高级 引擎 7": [
    "XUN Advanced Engine 7",
    "XUN 고급 엔진 7"
  ],
  "迅 高级 引擎 8": [
    "XUN Advanced Engine 8",
    "XUN 고급 엔진 8"
  ],
  "迅 高级 引擎 9": [
    "XUN Advanced Engine 9",
    "XUN 고급 엔진 9"
  ],
  "迅 高级 方向盘 1": [
    "XUN Advanced Steering Wheel 1",
    "XUN 고급 스티어링 휠 1"
  ],
  "迅 高级 方向盘 10": [
    "XUN Advanced Steering Wheel 10",
    "XUN 고급 스티어링 휠 10"
  ],
  "迅 高级 方向盘 2": [
    "XUN Advanced Steering Wheel 2",
    "XUN 고급 스티어링 휠 2"
  ],
  "迅 高级 方向盘 3": [
    "XUN Advanced Steering Wheel 3",
    "XUN 고급 스티어링 휠 3"
  ],
  "迅 高级 方向盘 4": [
    "XUN Advanced Steering Wheel 4",
    "XUN 고급 스티어링 휠 4"
  ],
  "迅 高级 方向盘 5": [
    "XUN Advanced Steering Wheel 5",
    "XUN 고급 스티어링 휠 5"
  ],
  "迅 高级 方向盘 6": [
    "XUN Advanced Steering Wheel 6",
    "XUN 고급 스티어링 휠 6"
  ],
  "迅 高级 方向盘 7": [
    "XUN Advanced Steering Wheel 7",
    "XUN 고급 스티어링 휠 7"
  ],
  "迅 高级 方向盘 8": [
    "XUN Advanced Steering Wheel 8",
    "XUN 고급 스티어링 휠 8"
  ],
  "迅 高级 方向盘 9": [
    "XUN Premium Steering Wheel 9",
    "XUN 프리미엄 스티어링 휠 9"
  ],
  "迅 高级 车轮 1": [
    "XUN Advanced Wheels 1",
    "XUN 고급 휠 1"
  ],
  "迅 高级 车轮 10": [
    "XUN Advanced Wheels 10",
    "XUN 고급 휠 10"
  ],
  "迅 高级 车轮 2": [
    "XUN Advanced Wheels 2",
    "XUN 고급 휠 2"
  ],
  "迅 高级 车轮 3": [
    "XUN Advanced Wheels 3",
    "XUN 고급 휠 3"
  ],
  "迅 高级 车轮 4": [
    "XUN Advanced Wheels 4",
    "XUN 고급 휠 4"
  ],
  "迅 高级 车轮 5": [
    "XUN Advanced Wheels 5",
    "XUN 고급 휠 5"
  ],
  "迅 高级 车轮 6": [
    "XUN Advanced Wheels 6",
    "XUN 고급 휠 6"
  ],
  "迅 高级 车轮 7": [
    "XUN Advanced Wheels 7",
    "XUN 고급 휠 7"
  ],
  "迅 高级 车轮 8": [
    "XUN Advanced Wheels 8",
    "XUN 고급 휠 8"
  ],
  "迅 高级 车轮 9": [
    "XUN Advanced Wheels 9",
    "XUN 고급 휠 9"
  ],
  "迅 高级车辆兑换券": [
    "XUN Premium Vehicle Voucher",
    "XUN 프리미엄 차량 바우처"
  ],
  "迅 高级车辆特殊箱": [
    "XUN Premium Vehicle Special Box",
    "XUN 프리미엄 차량 스페셜 박스"
  ],
  "迅 黄色车灯部件": [
    "XUN Yellow Headlight Part",
    "XUN 노란색 라이트 부품"
  ],
  "迅 黄色车膜": [
    "XUN Yellow Wrap",
    "XUN 노란색랩핑"
  ],
  "迅 黄金秘典加速器特效": [
    "XUN Golden Secret Booster Effect",
    "XUN Golden Secret Book부스터 효과"
  ],
  "迅 黑色加速器特效": [
    "XUN Black Booster Effect",
    "XUN 블랙 부스터 효과"
  ],
  "迅 黑色镀铬车膜": [
    "XUN Black Chrome Wrap",
    "XUN 블랙 크롬 도금 랩핑"
  ],
  "迅 黑金龙加速器特效": [
    "XUN Black Gold Dragon Booster Effect",
    "XUN 블랙 골드 드래곤 부스터 효과"
  ],
  "迅影 HT": [
    "Xunying HT",
    "Xunying HT"
  ],
  "迅影 Z7": [
    "Xunying Z7",
    "쉬닝 Z7"
  ],
  "迎春花护目镜": [
    "Jasmine Goggles",
    "자스민 고글"
  ],
  "迎春花气球": [
    "Winter Jasmine Balloon",
    "영춘화 풍선"
  ],
  "迎春花炫光": [
    "Jasmine Aura",
    "Jasmine 자스민 오라"
  ],
  "运动会队服": [
    "Sports Games Uniform",
    "스포츠 게임 유니폼"
  ],
  "运动型紫色方向盘": [
    "Sporty purple steering wheel",
    "스포티한 보라색 스티어링 휠"
  ],
  "运动型绿色方向盘": [
    "Sporty green steering wheel",
    "스포티한 녹색 스티어링 휠"
  ],
  "运动型蓝色方向盘": [
    "Sporty blue steering wheel",
    "스포티 블루 스티어링 휠"
  ],
  "运动型黄色方向盘": [
    "Sporty yellow steering wheel",
    "스포티한 노란색 스티어링 휠"
  ],
  "进击的舞狮宝石": [
    "Attack of the Lion Dance Gem",
    "사자춤 보석의 공격"
  ],
  "进击的舞狮车": [
    "Attack of the Lion Dance Car",
    "사자춤차의 습격"
  ],
  "进化奶瓶": [
    "Evolution Baby Bottle",
    "에볼루션 젖병"
  ],
  "进宝石": [
    "Input gems",
    "보석 입력"
  ],
  "迪斯欧德B手杖": [
    "Disorder B Cane",
    "디스오더 B 지팡이"
  ],
  "迪斯欧德头饰": [
    "Disorder Headband",
    "디스오더 머리띠"
  ],
  "迪斯欧德手杖": [
    "Disorder Cane",
    "디스오더 지팡이"
  ],
  "迪斯欧德气球": [
    "Disorder Balloon",
    "디스오더 풍선"
  ],
  "迪斯欧德金盒": [
    "Disorder Gold Box",
    "디스오더골드박스"
  ],
  "迪斯欧德金钥匙": [
    "Disorder Golden Key",
    "디스오더황금열쇠"
  ],
  "迪斯欧德金钥匙气球": [
    "Disorder Golden Key Balloon",
    "디스오더골든키 풍선"
  ],
  "迪斯欧德银盒": [
    "Disorder Silver Box",
    "디스오더실버박스"
  ],
  "迪斯欧德银钥匙": [
    "Disorder Silver Key",
    "디스오더은열쇠"
  ],
  "迷你九尾狐": [
    "Mini nine-tailed fox",
    "미니 구미호"
  ],
  "迷你佣人宝宝": [
    "Mini maid Bazzi",
    "미니메이드배찌"
  ],
  "迷你兵马俑宝宝": [
    "Mini Terracotta Bazzi",
    "미니병마용과 말 배찌"
  ],
  "迷你兵马俑皮蛋": [
    "Mini Terracotta Warriors Dao",
    "미니병마용다오"
  ],
  "迷你卡洛儿": [
    "Mini Carol",
    "미니캐롤"
  ],
  "迷你哮天犬": [
    "Mini Roaring Dog",
    "미니 으르렁거리는 개"
  ],
  "迷你四不像": [
    "Mini four looks",
    "미니 4룩"
  ],
  "迷你国庆熊猫": [
    "Mini National Day Panda",
    "미니 국경일 팬더"
  ],
  "迷你国庆熊猫气球": [
    "Mini National Day Panda Balloon",
    "미니 국경일 팬더 풍선"
  ],
  "迷你国庆熊猫车牌": [
    "Mini National Day Panda License Plate",
    "미니 국경일 팬더 번호판"
  ],
  "迷你圣诞树": [
    "Mini Christmas Tree",
    "미니 크리스마스 트리"
  ],
  "迷你圣诞老人宠物": [
    "Mini Santa Pet",
    "미니 산타 애완동물"
  ],
  "迷你宝箱": [
    "Mini Treasure Chest",
    "미니 보물상자"
  ],
  "迷你小船气球": [
    "Mini Boat Balloon",
    "미니보트 풍선"
  ],
  "迷你幸运礼盒": [
    "Mini Lucky Gift Box",
    "미니 행운의 선물 상자"
  ],
  "迷你幼崽企鹅": [
    "Miniature baby penguin",
    "미니어처 아기 펭귄"
  ],
  "迷你彩虹气球": [
    "Mini Rainbow Balloon",
    "미니 무지개 풍선"
  ],
  "迷你恶魔皮蛋": [
    "Mini Devil Dao",
    "미니데빌다오"
  ],
  "迷你探险队羊驼": [
    "Mini Expedition Alpaca",
    "미니 원정대 알파카"
  ],
  "迷你旗袍卡洛儿": [
    "Mini cheongsam Carol",
    "미니 치파오 캐롤"
  ],
  "迷你无名": [
    "Mini nameless",
    "이름없는 미니"
  ],
  "迷你月兔": [
    "Mini Moon Rabbit",
    "미니달토끼"
  ],
  "迷你月饼": [
    "Mini Mooncakes",
    "미니 월병"
  ],
  "迷你松鼠": [
    "Mini Squirrel",
    "미니 다람쥐"
  ],
  "迷你棕鬓马": [
    "Mini Brown Sideburns",
    "미니 브라운 구레나룻"
  ],
  "迷你猫咪宠物": [
    "Mini Cat Pet",
    "미니 고양이 애완동물"
  ],
  "迷你甜甜圈": [
    "Mini Donuts",
    "미니 도넛"
  ],
  "迷你电扇手杖": [
    "Mini Fan Cane",
    "미니 선풍기 지팡이"
  ],
  "迷你白蝙蝠": [
    "Mini White Bat",
    "미니흰박쥐"
  ],
  "迷你神兽-麒": [
    "Mini mythical beast-Qi",
    "미니신화수-치"
  ],
  "迷你神兽-麟": [
    "Mini mythical beast-Lin",
    "미니신화수-린"
  ],
  "迷你积木宝宝": [
    "Mini Brick Bazzi",
    "미니 블록배찌"
  ],
  "迷你积木皮蛋": [
    "Mini building blocks Dao",
    "미니 블록다오"
  ],
  "迷你积木黑妞": [
    "Mini building blocks Dizni",
    "미니 빌딩 블록디지니"
  ],
  "迷你绅士帽头饰": [
    "Mini Gentleman Hat Headband",
    "미니신사모자 머리띠"
  ],
  "迷你缝制玩偶": [
    "Mini sewing doll",
    "미니 봉제인형"
  ],
  "迷你美人鱼": [
    "Mini Mermaid",
    "미니 인어"
  ],
  "迷你美人鱼雯雯": [
    "Mini Mermaid Wenwen",
    "미니인어원원"
  ],
  "迷你花狐貂": [
    "Mini flower fox marten",
    "미니꽃여우담비"
  ],
  "迷你茜茜": [
    "Mini Cici",
    "미니시시"
  ],
  "迷你莉亚": [
    "Mini Leah",
    "미니리아"
  ],
  "迷你莱恩": [
    "Mini Ryan",
    "미니라이언"
  ],
  "迷你赤马": [
    "Mini Red Horse",
    "미니 빨간 말"
  ],
  "迷你足球": [
    "Mini Football",
    "미니 축구"
  ],
  "迷你踏板车 Z7+": [
    "Mini Scooter Z7+",
    "미니 스쿠터 Z7+"
  ],
  "迷你迪斯欧德": [
    "Mini Disorder",
    "미니 디스오더"
  ],
  "迷你醒狮": [
    "Mini Lion Wake",
    "미니 라이온 웨이크"
  ],
  "迷你雯雯": [
    "Mini Wenwen",
    "미니원원"
  ],
  "迷你雯雯衣架": [
    "Mini Wenwen Clothes Hanger",
    "미니 원원 옷걸이"
  ],
  "迷你雷神之锤": [
    "Mini Quake",
    "미니 퀘이크"
  ],
  "迷你露米": [
    "Mini Lumi",
    "미니 루미"
  ],
  "迷你青龙宝宝": [
    "Mini Azure Dragon Hatchling",
    "미니 아기 청룡"
  ],
  "迷你青龙宝宝气球": [
    "Mini Blue Dragon Bazzi Balloon",
    "Mini Blue Dragon 배찌 풍선"
  ],
  "迷你音箱": [
    "Mini Speaker",
    "미니 스피커"
  ],
  "迷你魔法茜茜": [
    "Mini Magic Cici",
    "미니 매직시시"
  ],
  "迷你鱿鱼船长": [
    "Mini Captain Squid",
    "미니 선장 오징어"
  ],
  "迷你黄牛": [
    "Mini Scalper",
    "미니 암표상"
  ],
  "迷你黄金斗篷宝宝": [
    "Mini Gold Cloak Bazzi",
    "미니금망토배찌"
  ],
  "迷你黄金石像": [
    "Mini gold stone statue",
    "미니 금석상"
  ],
  "迷你黄金足球": [
    "Mini Golden Football",
    "미니 골든 풋볼"
  ],
  "迷你黄金黑鸟": [
    "Mini Gold Blackbird",
    "미니 골드 블랙버드"
  ],
  "迷你黑蝙蝠": [
    "Mini Black Bat",
    "미니검은박쥐"
  ],
  "迷你黑鸟": [
    "Mini Blackbird",
    "미니 블랙버드"
  ],
  "迷你龙舟": [
    "Mini Dragon Boat",
    "미니 드래곤 보트"
  ],
  "迷你龙舟粽子": [
    "Mini Dragon Boat Zongzi",
    "미니 드래곤 보트 종즈"
  ],
  "追击战气球": [
    "Chasing Balloon",
    "추격전 풍선"
  ],
  "逆战的舞狮宝石": [
    "The lion dance gem of defiance",
    "반항의 사자춤 보석"
  ],
  "逆战的舞狮车": [
    "The lion dance car that defies the war",
    "전쟁을 거스르는 사자춤차"
  ],
  "透视护目镜": [
    "See-through Goggles",
    "Perspective 고글"
  ],
  "通行证升级券": [
    "Pass upgrade coupon",
    "패스 업그레이드 쿠폰"
  ],
  "通行证宝石": [
    "Pass Gem",
    "패스 젬"
  ],
  "道具888 9": [
    "Props 888 9",
    "소품 888 9"
  ],
  "道具卡包": [
    "Prop Card Pack",
    "소품 카드 팩"
  ],
  "道具变更卡": [
    "Prop change card",
    "소품 변경 카드"
  ],
  "道具变更卡使用券": [
    "Item change card coupon",
    "상품 변경 카드 쿠폰"
  ],
  "道具变更卡气球": [
    "Item change card Balloon",
    "아이템 변경 카드 풍선"
  ],
  "道具换位卡": [
    "Prop Transposition Card",
    "전위 전치 카드"
  ],
  "道具换位卡使用券": [
    "Prop swap card coupon",
    "소품 교환 카드 쿠폰"
  ],
  "道具换位卡头饰": [
    "Prop Transposition Card Headband",
    "Prop 조옮김 카드 머리띠"
  ],
  "道具购物车 迅": [
    "Props Shopping Cart XUN",
    "소품 장바구니 XUN"
  ],
  "道具车幸运礼包": [
    "Prop Car Lucky Gift Pack",
    "소품 자동차 행운 선물 팩"
  ],
  "道华": [
    "Daohua",
    "다오화"
  ],
  "道士姜太公": [
    "Taoist Jiang Ziya",
    "도사 강태공"
  ],
  "道明宝宝": [
    "Daoming Bazzi",
    "다오밍 배찌"
  ],
  "道明宝宝气球": [
    "Daoming Bazzi Balloon",
    "다오밍 배찌 풍선"
  ],
  "遮阳伞头饰": [
    "Parasol Headband",
    "파라솔 머리띠"
  ],
  "邋遢的马桶精灵": [
    "The Dirty Toilet Elf",
    "더러운 화장실 요정"
  ],
  "郁金香车牌": [
    "Tulip license plate",
    "튤립 번호판"
  ],
  "部件收藏家宝石": [
    "Part Collector Gem",
    "부품 수집가 보석"
  ],
  "酷企鹅": [
    "Cool Penguin",
    "멋진 펭귄"
  ],
  "酷企鹅 Z7": [
    "Cool Penguin Z7",
    "멋진 펭귄 Z7"
  ],
  "酷企鹅头饰": [
    "Cool Penguin Headband",
    "쿨 펭귄 머리띠"
  ],
  "酷企鹅寿司": [
    "Cool Penguin Sushi",
    "멋진 펭귄 스시"
  ],
  "酷企鹅拉面": [
    "Cool Penguin Ramen",
    "멋진 펭귄 라면"
  ],
  "酷企鹅气球": [
    "Cool Penguin Balloon",
    "멋진 펭귄 풍선"
  ],
  "酷企鹅油料箱": [
    "Cool Penguin Fuel Tank",
    "멋진 펭귄 연료 탱크"
  ],
  "酷企鹅车架": [
    "Cool Penguin Frame",
    "멋진 펭귄 프레임"
  ],
  "酷企鹅车牌": [
    "Cool Penguin License Plate",
    "멋진 펭귄 번호판"
  ],
  "酷币": [
    "K-Coin",
    "코인"
  ],
  "酷币头饰": [
    "K-Coin Headband",
    "K 코인 머리띠"
  ],
  "酷币手杖": [
    "K-Coin Cane",
    "K 코인 지팡이"
  ],
  "酷币护目镜": [
    "K-Coin Goggles",
    "K 코인 고글"
  ],
  "酷币气球": [
    "K-Coin Balloon",
    "K 코인 풍선"
  ],
  "酷金护目镜": [
    "Cool Gold Goggles",
    "쿨골드 고글"
  ],
  "酸甜草莓头饰": [
    "Sweet and Sour Strawberry Headband",
    "새콤달콤 딸기 머리띠"
  ],
  "酸甜草莓气球": [
    "Sour and Sweet Strawberry Balloon",
    "새콤 달콤한 딸기 풍선"
  ],
  "醒狮娃娃": [
    "Lion Awakening Doll",
    "사자 각성 인형"
  ],
  "醒狮气球": [
    "Lion Dance Balloon",
    "사자 깨우기 풍선"
  ],
  "里昂宝石": [
    "Leon Gem",
    "레온 보석"
  ],
  "重庆888车牌": [
    "Chongqing 888 license plate",
    "충칭 888 번호판"
  ],
  "重置扳手": [
    "Reset Wrench",
    "렌치 재설정"
  ],
  "重阳节糕点": [
    "Double Ninth Festival cakes",
    "중구절 케이크"
  ],
  "重阳节菊花头饰": [
    "Double Ninth Festival Chrysanthemum Headband",
    "중양절 국화 머리띠"
  ],
  "野兽令牌": [
    "Beast Token",
    "야수 토큰"
  ],
  "野兽幸运宝石": [
    "Beast Lucky Gem",
    "비스트 럭키젬"
  ],
  "野兽幸运宝石气球": [
    "Beast Lucky Gem Balloon",
    "비스트 럭키젬 풍선"
  ],
  "野餐篮": [
    "Picnic Basket",
    "피크닉 바구니"
  ],
  "野马敞篷跑车 迅": [
    "Mustang Roadster XUN",
    "머스탱 로드스터 XUN"
  ],
  "野马敞篷跑车气球": [
    "Mustang Roadster Balloon",
    "머스탱 로드스터 풍선"
  ],
  "野马敞蓬跑车": [
    "Mustang Roadster",
    "머스탱 로드스터"
  ],
  "金光闪耀车手栏背景": [
    "Golden Shining Rider Slot Background",
    "황금빛이 빛나는 거대한 바위 배경"
  ],
  "金兔 V1": [
    "Golden Rabbit V1",
    "황금토끼 V1"
  ],
  "金刚龙 9": [
    "King Kong Dragon 9",
    "킹콩 드래곤 9"
  ],
  "金刚龙 9 더미": [
    "Armored Dragon 9 Dummy",
    "금강룡 9 더미"
  ],
  "金块头饰": [
    "Gold Nugget Headband",
    "골드너겟 머리띠"
  ],
  "金块气球": [
    "Gold Nugget Balloon",
    "골드너겟 풍선"
  ],
  "金士顿气球": [
    "Kingston Balloon",
    "킹스턴 풍선"
  ],
  "金字塔头饰": [
    "Pyramid Headband",
    "피라미드 머리띠"
  ],
  "金字塔手杖": [
    "Pyramid Cane",
    "피라미드 지팡이"
  ],
  "金属框护目镜": [
    "Metal Frame Goggles",
    "금속 프레임 고글"
  ],
  "金币卡(100)": [
    "Lucci Card(100)",
    "루찌카드(100)"
  ],
  "金币卡(1000)": [
    "Lucci Card(1000)",
    "루찌카드(1000)"
  ],
  "金币卡(10万金币)": [
    "Lucci Card (100,000 Lucci)",
    "루찌카드 (100,000루찌)"
  ],
  "金币卡(1万金币)": [
    "Lucci Card (10,000 Lucci)",
    "루찌카드 (10,000루찌)"
  ],
  "金币卡(200)": [
    "Lucci Card(200)",
    "루찌카드(200)"
  ],
  "金币卡(300)": [
    "Lucci Card(300)",
    "루찌카드(300)"
  ],
  "金币卡(500)": [
    "Lucci Card(500)",
    "루찌카드(500)"
  ],
  "金币卡(5000)": [
    "Lucci Card(5000)",
    "루찌카드(5000)"
  ],
  "金币手杖": [
    "Lucci Cane",
    "루찌 지팡이"
  ],
  "金币扩充包": [
    "Lucci Expansion Pack",
    "루찌 확장팩"
  ],
  "金币袋": [
    "Lucci bag",
    "루찌백"
  ],
  "金榜提名气球": [
    "Gold List Nominated Balloon",
    "골드리스트 후보 풍선"
  ],
  "金牌宝石": [
    "Gold Medal Gemstone",
    "금메달 원석"
  ],
  "金牌气球": [
    "Gold Medal Balloon",
    "금메달 풍선"
  ],
  "金牌礼盒": [
    "Gold Medal Gift Box",
    "금메달 선물 상자"
  ],
  "金牛座小强": [
    "Taurus Mos",
    "타우루스모스"
  ],
  "金牛座小强气球": [
    "Taurus Mos Balloon",
    "황소자리 모스 풍선"
  ],
  "金牛座气球": [
    "Taurus Balloon",
    "황소자리 풍선"
  ],
  "金牛角头饰": [
    "Golden Ox Horn Headband",
    "황금 소뿔 머리띠"
  ],
  "金猪升级包": [
    "Golden Pig Upgrade Package",
    "황금돼지 업그레이드 패키지"
  ],
  "金猪头饰": [
    "Golden Pig Headband",
    "황금돼지 머리띠"
  ],
  "金猪护目镜": [
    "Golden Pig Goggles",
    "황금돼지 고글"
  ],
  "金猪祈福车 R4": [
    "Golden Pig Prayer Vehicle R4",
    "황금돼지 기도차 R4"
  ],
  "金猪祈福车PRO": [
    "Golden Pig Prayer Car PRO",
    "황금돼지 기도차 PRO"
  ],
  "金猪车牌": [
    "Golden Pig License Plate",
    "황금돼지 번호판"
  ],
  "金猪钻石升级箱": [
    "Golden Pig Diamond Upgrade Box",
    "황금돼지 다이아몬드 업그레이드 상자"
  ],
  "金猪闹春气球": [
    "Golden Pig Spring Balloon",
    "황금돼지 봄 풍선"
  ],
  "金猪鸿运车SR": [
    "Golden Pig Lucky Car SR",
    "황금돼지 행운자동차 SR"
  ],
  "金福红包": [
    "Jinfu red envelope",
    "진푸 빨간 봉투"
  ],
  "金箍棒": [
    "Golden Cudgel",
    "황금 곤봉"
  ],
  "金色中国宝石": [
    "Golden Chinese Gemstone",
    "황금 중국 보석"
  ],
  "金色地球仪": [
    "Golden Globe",
    "골든 글로브"
  ],
  "金色城镇宝石": [
    "Golden Town Gem",
    "골든 타운 젬"
  ],
  "金色巴西宝石": [
    "Golden Brazilian Gemstone",
    "황금 브라질 보석"
  ],
  "金色希腊宝石": [
    "Golden Greek Gemstone",
    "황금 그리스 보석"
  ],
  "金色年华炫光": [
    "Golden Years Aura",
    "골든 이어스 오라"
  ],
  "金色意大利宝石": [
    "Golden Italian Gemstone",
    "황금 이탈리아 보석"
  ],
  "金色招待券": [
    "Golden Hospitality Voucher",
    "골든 환대 바우처"
  ],
  "金色森林宝石": [
    "Golden Forest Gem",
    "황금 숲 보석"
  ],
  "金色沙漠宝石": [
    "Golden Desert Gem",
    "황금사막 보석"
  ],
  "金色法国宝石": [
    "Golden French Gemstone",
    "황금 프랑스 보석"
  ],
  "金色礼盒": [
    "Golden Gift Box",
    "황금 선물 상자"
  ],
  "金色英国宝石": [
    "Golden British Gemstone",
    "영국 황금 보석"
  ],
  "金色蜘蛛网": [
    "Golden Spider Web",
    "황금 거미줄"
  ],
  "金色部件箱": [
    "Gold Parts Box",
    "골드 부품 상자"
  ],
  "金色铁环 9": [
    "Golden Iron Ring 9",
    "금철반지9"
  ],
  "金色韩国宝石": [
    "Golden Korean Gemstone",
    "한국 황금보석"
  ],
  "金菲": [
    "Jin Fei",
    "진페이"
  ],
  "金质幸运宝箱": [
    "Gold Lucky Chest",
    "골드 럭키 상자"
  ],
  "金质挑战者气球": [
    "Gold Challenger Balloon",
    "골든챌린저 풍선"
  ],
  "金银岛中巴 V1": [
    "Treasure Island Minibus V1",
    "보물섬 미니버스 V1"
  ],
  "金银岛中巴 迅": [
    "Treasure Island CMB XUN",
    "보물섬 CMB XUN"
  ],
  "金鱼头饰": [
    "Goldfish Headband",
    "금붕어 머리띠"
  ],
  "鑫鑫": [
    "Xinxin",
    "신신"
  ],
  "鑫鑫后羿装": [
    "Xinxin Houyi costume",
    "신신호이 의상"
  ],
  "鑫鑫黑金龙装": [
    "Xinxin Black Gold Dragon Outfit",
    "신신블랙 골드 드래곤 의상"
  ],
  "针嘴兽 X": [
    "Needle-mouthed beast X",
    "바늘입 짐승 X"
  ],
  "针手杖": [
    "Needle Cane",
    "바늘 지팡이"
  ],
  "钓鱼卡": [
    "Fishing Card",
    "낚시 카드"
  ],
  "钛合金齿轮": [
    "Titanium Alloy Gear",
    "티타늄 합금 기어"
  ],
  "钛合金齿轮气球": [
    "Titanium Alloy Gear Balloon",
    "티타늄 합금 기어 풍선"
  ],
  "钟楼宝石": [
    "Clock Tower Gem",
    "시계탑 보석"
  ],
  "钢甲战车 9": [
    "Steel Armored Chariot 9",
    "강철장갑전차 9"
  ],
  "钢盔气球": [
    "Steel Helmet Balloon",
    "스틸헬멧 풍선"
  ],
  "钢笔头饰": [
    "Fountain Pen Headband",
    "만년필 머리띠"
  ],
  "钢笔手杖": [
    "Fountain Pen Cane",
    "만년필 지팡이"
  ],
  "钢铁合金 V1": [
    "Steel Solid V1",
    "스틸솔리드 V1"
  ],
  "钢铁合金 V1卡片": [
    "Steel Solid V1 Card",
    "스틸솔리드 V1 카드"
  ],
  "钢铁合金 迅": [
    "Steel Solid XUN",
    "스틸솔리드 XUN"
  ],
  "钢铁宝宝SR": [
    "Steel Bazzi SR",
    "스틸배찌SR"
  ],
  "钢铁宝宝手杖": [
    "Steel Bazzi Cane",
    "스틸배찌 지팡이"
  ],
  "钻戒头饰": [
    "Diamond Ring Headband",
    "다이아몬드 반지 머리띠"
  ],
  "钻戒气球": [
    "Diamond Ring Balloon",
    "다이아몬드 반지 풍선"
  ],
  "钻石像素礼盒": [
    "Diamond Pixel Gift Box",
    "다이아몬드 픽셀 선물 상자"
  ],
  "钻石头饰": [
    "Diamond Headband",
    "다이아몬드 머리띠"
  ],
  "铁叉手杖": [
    "Iron fork Cane",
    "익차 지팡이"
  ],
  "铁桶气球": [
    "Iron Bucket Balloon",
    "철통 풍선"
  ],
  "铁甲合金 V1": [
    "Iron Armor Solid V1",
    "Iron Armor솔리드 V1"
  ],
  "铁甲合金 V1卡片": [
    "Iron Armor Solid V1 Card",
    "아이언아머 솔리드 V1 카드"
  ],
  "铁质挑战者气球": [
    "Iron Challenger Balloon",
    "아이언 챌린저 풍선"
  ],
  "铃铛猫气球": [
    "Bell Cat Balloon",
    "방울 고양이 풍선"
  ],
  "铃铛花": [
    "Bell Flower",
    "종꽃"
  ],
  "铅笔": [
    "Pencil",
    "연필"
  ],
  "铅笔头饰": [
    "Pencil Headband",
    "연필 머리띠"
  ],
  "铅笔气球": [
    "Pencil Balloon",
    "연필 풍선"
  ],
  "铅笔车牌": [
    "Pencil License Plate",
    "연필 번호판"
  ],
  "铜牌宝石": [
    "Bronze Gemstone",
    "청동 원석"
  ],
  "铜牌气球": [
    "Bronze Balloon",
    "동메달 풍선"
  ],
  "铜牌礼盒": [
    "Bronze Medal Gift Box",
    "동메달 선물 상자"
  ],
  "铜锣气球": [
    "Gong Balloon",
    "공 풍선"
  ],
  "铲车 9": [
    "Forklift 9",
    "지게차 9"
  ],
  "银勋 HT+": [
    "Eunxun HT+",
    "은쉰 HT+"
  ],
  "银月剑 9": [
    "Silver Moon Sword 9",
    "은월검 9"
  ],
  "银月剑 9 手杖": [
    "Silver Moon Sword 9 Cane",
    "은월검 9 지팡이"
  ],
  "银月剑 9 气球": [
    "Silver Moon Sword 9 Balloon",
    "은월검 9호 풍선"
  ],
  "银月剑 9 炫光": [
    "Silver Moon Sword 9 Aura",
    "은월검 9 오라"
  ],
  "银月剑头饰": [
    "Silver Moon Sword Headband",
    "Silver Moon Sword 머리띠"
  ],
  "银月剑宝石": [
    "Silver Moon Sword Gem",
    "실버문 소드 젬"
  ],
  "银河印迹": [
    "Galaxy Skid Mark",
    "Galaxy스키드 마크"
  ],
  "银牌宝石": [
    "Silver Gemstone",
    "실버 원석"
  ],
  "银牌气球": [
    "Silver Balloon",
    "은메달 풍선"
  ],
  "银牌礼盒": [
    "Silver Gift Box",
    "은색 선물 상자"
  ],
  "银狐护目镜": [
    "Silver Fox Goggles",
    "실버폭스 고글"
  ],
  "银色中国宝石": [
    "Silver Chinese Gemstone",
    "중국 은보석"
  ],
  "银色像素宝石": [
    "Silver Pixel Gem",
    "실버 픽셀 보석"
  ],
  "银色印迹": [
    "Silver Skid Mark",
    "실버 크롬드 마크"
  ],
  "银色地球仪": [
    "Silver Globe",
    "실버 글로브"
  ],
  "银色城镇宝石": [
    "Silver Town Gem",
    "실버 타운 젬"
  ],
  "银色巴西宝石": [
    "Silver Brazilian Gemstone",
    "실버 브라질 원석"
  ],
  "银色希腊宝石": [
    "Silver Greek Gemstone",
    "실버 그리스 원석"
  ],
  "银色意大利宝石": [
    "Silver Italian Gemstone",
    "이탈리아 실버 원석"
  ],
  "银色森林宝石": [
    "Silver Forest Gem",
    "실버 포레스트 젬"
  ],
  "银色水气球": [
    "Silver Water Balloon",
    "은빛 물 풍선"
  ],
  "银色沙漠宝石": [
    "Silver Desert Gem",
    "은사막 보석"
  ],
  "银色法国宝石": [
    "Silver French Gemstone",
    "프랑스 실버 원석"
  ],
  "银色炸弹": [
    "Silver Bomb",
    "은 폭탄"
  ],
  "银色礼盒": [
    "Silver gift box",
    "은색 선물 상자"
  ],
  "银色英国宝石": [
    "Silver British Gemstone",
    "영국 실버 원석"
  ],
  "银色部件箱": [
    "Silver Parts Box",
    "실버 부품 상자"
  ],
  "银色铁环 9": [
    "Silver Iron Ring 9",
    "은철반지9"
  ],
  "银色韩国宝石": [
    "Silver Korean Gemstone",
    "한국 은보석"
  ],
  "银质幸运宝箱": [
    "Silver Lucky Chest",
    "실버 럭키 상자"
  ],
  "银质挑战者气球": [
    "Silver Challenger Balloon",
    "실버 챌린저 풍선"
  ],
  "锁孔": [
    "Cichol",
    "키홀"
  ],
  "锁孔之翼炫光": [
    "Cichol Wings Aura",
    "키홀 윙스 오라"
  ],
  "锁孔气球": [
    "Cichol Balloon",
    "키홀 풍선"
  ],
  "锅炉气球": [
    "Boiler Balloon",
    "보일러 풍선"
  ],
  "锅盖手杖": [
    "Pot Lid Cane",
    "냄비 뚜껑 지팡이"
  ],
  "键盘车牌": [
    "Keyboard License Plate",
    "키보드 번호판"
  ],
  "镀铬爆烈 V1": [
    "Chrome Burst V1",
    "크롬 도금 버스트 V1"
  ],
  "镀铬爆烈 V1卡片": [
    "Chrome Burst V1 Card",
    "크롬 도금 버스트 V1 카드"
  ],
  "镜球头饰": [
    "Mirror Ball Headband",
    "미러볼 머리띠"
  ],
  "镜球气球": [
    "Mirror Ball Balloon",
    "미러볼 풍선"
  ],
  "长矛手杖": [
    "Spear Cane",
    "스피어 지팡이"
  ],
  "门神": [
    "Door Guardian",
    "문지기 신"
  ],
  "闪烁熊猫 HT+": [
    "Flash Panda HT+",
    "플래시 팬더 HT+"
  ],
  "闪电侠 Z7": [
    "Flash Z7",
    "플래시 Z7"
  ],
  "闪电侠PRO": [
    "The Flash PRO",
    "플래시 PRO"
  ],
  "闪电侠SR": [
    "The Flash SR",
    "플래시 SR"
  ],
  "闪电侠SR SE": [
    "Flash SR SE",
    "플래시 SR SE"
  ],
  "闪电护目镜": [
    "Lightning Goggles",
    "번개 고글"
  ],
  "闪蓝星炫": [
    "Flash blue star dazzle",
    "플래시 블루 스타 눈부심"
  ],
  "闪迪气球": [
    "San Disk Balloon",
    "SanDisk 풍선"
  ],
  "问号头饰": [
    "Question Mark Headband",
    "물음표 머리띠"
  ],
  "闹钟头饰": [
    "Alarm Clock Headband",
    "알람시계 머리띠"
  ],
  "闹钟气球": [
    "Alarm Clock Balloon",
    "알람시계 풍선"
  ],
  "防尘眼镜 B款式": [
    "Dust-proof glasses Style B",
    "방진안경 스타일 B"
  ],
  "防尘眼镜 Y款式": [
    "Dust-proof glasses Y style",
    "방진 안경 Y 스타일"
  ],
  "防御力+100%卡片": [
    "Defense +100% card",
    "방어력 +100% 카드"
  ],
  "防御力+50%卡片": [
    "Defense +50% card",
    "방어력 +50% 카드"
  ],
  "防毒面具": [
    "Gas Mask",
    "방독면"
  ],
  "阿凯": [
    "Akai",
    "아카이"
  ],
  "阿凯 더미": [
    "Kai Dummy",
    "카이 더미"
  ],
  "阿凯气球": [
    "Akai Balloon",
    "아카이 풍선"
  ],
  "阿努比斯 9": [
    "Anubis 9",
    "아누비스 9"
  ],
  "阿呆": [
    "Adai",
    "아다이"
  ],
  "阿哥": [
    "Ago",
    "아거"
  ],
  "阿哥气球": [
    "Ago Balloon",
    "아거 풍선"
  ],
  "阿嘉": [
    "Aja",
    "아자"
  ],
  "阿嘉气球": [
    "Aja Balloon",
    "아자 풍선"
  ],
  "阿宝": [
    "Abao",
    "아바오"
  ],
  "阿尔贝特": [
    "Albert",
    "알베르트"
  ],
  "阿尔贝特气球": [
    "Albert Balloon",
    "알베르트 풍선"
  ],
  "阿斯加德箱": [
    "Asgard Box",
    "아스가르드 상자"
  ],
  "阿斯特拉：金晶 迅": [
    "Astra Gold XUN",
    "아스트라 골드 XUN"
  ],
  "阿斯特拉：钻石 迅": [
    "Astra Diamond XUN",
    "아스트라 다이아몬드 XUN"
  ],
  "阿星": [
    "A Xing",
    "아 싱"
  ],
  "阿比斯头饰": [
    "Abyss Headband",
    "Abyss 머리띠"
  ],
  "阿比斯手杖": [
    "Abyss Cane",
    "Abyss 지팡이"
  ],
  "阿比斯气球": [
    "Abyss Balloon",
    "어비스 풍선"
  ],
  "阿比斯炫光": [
    "Abyss Aura",
    "어비스 오라"
  ],
  "阿比斯箱": [
    "Abyss Box",
    "심연의 상자"
  ],
  "阿泰尔": [
    "Altair",
    "알타이르"
  ],
  "阿泰尔气球": [
    "Altair Balloon",
    "알타이르 풍선"
  ],
  "阿特密斯 9": [
    "Artemis 9",
    "아르테미스 9"
  ],
  "阿特密斯 V1": [
    "Artemis V1",
    "아르테미스 V1"
  ],
  "阿特密斯 X": [
    "Artemis X",
    "아르테미스 X"
  ],
  "陆战舰 9": [
    "Line Battleship 9",
    "라인배틀쉽9"
  ],
  "陆战舰 9（网吧）": [
    "Line Battleship 9 (Internet Cafe)",
    "라인전함9(인터넷카페)"
  ],
  "陆战舰 HT": [
    "Land Battleship HT",
    "육상전함HT"
  ],
  "陆战舰 HT+": [
    "Line Battleship HT+",
    "라인 전함 HT+"
  ],
  "陆战舰 Z7": [
    "Land Battleship Z7",
    "육상전함 Z7"
  ],
  "陆战舰 Z7-R": [
    "Land Battleship Z7-R",
    "육전함 Z7-R"
  ],
  "陆战舰Z7无限券": [
    "Line Battleship Z7 Unlimited Coupon",
    "라인배틀쉽Z7 무제한 쿠폰"
  ],
  "陕西888车牌": [
    "Shaanxi 888 license plate",
    "산시성 888 번호판"
  ],
  "随机卡片": [
    "Random Card",
    "랜덤 카드"
  ],
  "隐藏车辆宝石": [
    "Hidden Vehicle Gem",
    "숨겨진 차량 보석"
  ],
  "雅典娜": [
    "Athena",
    "아테나"
  ],
  "雅典娜气球": [
    "Athena Balloon",
    "아테나 풍선"
  ],
  "雅典娜黄金喷漆": [
    "Athena Gold Paint",
    "아테나골드 페인트"
  ],
  "雅典娜黄金染色剂": [
    "Athena Gold Dye",
    "아테나골드 염색약"
  ],
  "雨刷护目镜": [
    "Wiper Goggles",
    "와이퍼 고글"
  ],
  "雨衣宝宝": [
    "Raincoat Bazzi",
    "Raincoat배찌"
  ],
  "雪人 9": [
    "Snowman 9",
    "눈사람 9"
  ],
  "雪人 迅": [
    "Snowman XUN",
    "눈사람 XUN"
  ],
  "雪人凯罗": [
    "Snowman Kairo",
    "눈사람카이로"
  ],
  "雪人印迹": [
    "Snowman Skid Mark",
    "Snowman스키드 마크"
  ],
  "雪人头饰": [
    "Snowman Headband",
    "눈사람 머리띠"
  ],
  "雪人宝宝气球": [
    "Snowman Bazzi Balloon",
    "눈사람배찌 풍선"
  ],
  "雪人手套气球": [
    "Snowman Gloves Balloon",
    "눈사람 장갑 풍선"
  ],
  "雪人玩具": [
    "Snowman Toy",
    "눈사람 장난감"
  ],
  "雪晶球气球": [
    "Snow Crystal Ball Balloon",
    "눈수정구 풍선"
  ],
  "雪花冰晶炫光": [
    "Snowflake Ice Crystal Aura",
    "눈송이 얼음 결정 오라"
  ],
  "雪花头饰": [
    "Snowflake Headband",
    "눈송이 머리띠"
  ],
  "雪花宝石": [
    "Snowflake Gem",
    "눈송이 보석"
  ],
  "雪花护目镜": [
    "Snowflake Goggles",
    "Snowflake 고글"
  ],
  "雪花结晶": [
    "Snowflake Crystal",
    "눈송이 결정"
  ],
  "雯雯": [
    "Wenwen",
    "원원"
  ],
  "雯雯乘务员装": [
    "Wenwen flight attendant outfit",
    "원원승무원 복장"
  ],
  "雯雯月下金花装": [
    "Wenwen golden flower dress under the moon",
    "원원 달빛 아래 황금꽃 의상"
  ],
  "雯雯气球": [
    "Wenwen Balloon",
    "원원 풍선"
  ],
  "雯雯爱心气球": [
    "Wenwen Heart Balloon",
    "원원 하트 풍선"
  ],
  "雯雯牛仔服饰": [
    "Wenwen Denim Clothing",
    "원원데님 의류"
  ],
  "雯雯的幸运宝石": [
    "Wenwen’s lucky gem",
    "원원의 행운의 보석"
  ],
  "雯雯的幸运宝石气球": [
    "Wenwen’s Lucky Gem Balloon",
    "원원의 행운의 보석 풍선"
  ],
  "雯雯端午装": [
    "Wenwen Dragon Boat Festival Outfit",
    "원원용선축제 의상"
  ],
  "雯雯说唱歌手装": [
    "Wenwen rapper outfit",
    "원원래퍼 의상"
  ],
  "雷电炫光": [
    "Thunder Aura",
    "천둥 오라"
  ],
  "雷神之锤 X": [
    "Quake X",
    "퀘이크 X"
  ],
  "雷神之锤头饰": [
    "Quake Headband",
    "토르의 망치 머리띠"
  ],
  "雷神之锤手杖": [
    "Thor's Hammer Cane",
    "토르의 망치 지팡이"
  ],
  "雷神之锤气球": [
    "Quake Balloon",
    "토르의 망치가 풍선으로 떠오릅니다"
  ],
  "雷霆 9": [
    "Thunderbolt 9",
    "썬더볼트 9"
  ],
  "雷霆 HT": [
    "Thunderbolt HT",
    "썬더볼트 HT"
  ],
  "雷霆 HT LE": [
    "Thunderbolt HT LE",
    "썬더볼트 HT LE"
  ],
  "雷霆 HT+": [
    "Thunderbolt HT+",
    "썬더볼트 HT+"
  ],
  "雷霆 HT-B": [
    "Thunderbolt HT-B",
    "썬더볼트 HT-B"
  ],
  "雷霆 HT-S": [
    "Thunderbolt HT-S",
    "썬더볼트 HT-S"
  ],
  "雷霆 R4": [
    "Thunderbolt R4",
    "썬더볼트 R4"
  ],
  "雷霆 SR": [
    "Thunderbolt SR",
    "썬더볼트 SR"
  ],
  "雷霆 V1": [
    "Thunderbolt V1",
    "썬더볼트 V1"
  ],
  "雷霆 X": [
    "Thunderbolt X",
    "썬더볼트 X"
  ],
  "雷霆 X气球": [
    "Thunderbolt X Balloon",
    "썬더볼트 X 풍선"
  ],
  "雷霆 Z7": [
    "Thunderbolt Z7",
    "썬더볼트 Z7"
  ],
  "雷霆 Z7-LE": [
    "Thunderbolt Z7-LE",
    "썬더볼트 Z7-LE"
  ],
  "雷霆HTLE无限券": [
    "Thunderbolt HTLE Unlimited Coupon",
    "썬더볼트HTLE 무제한 쿠폰"
  ],
  "雷霆PRO": [
    "Thunderbolt PRO",
    "썬더볼트PRO"
  ],
  "雷霆PRO-S型": [
    "Thunderbolt PRO-S Type",
    "썬더볼트PRO-S 유형"
  ],
  "雷霆凤翼炫光": [
    "Thunderbolt Phoenix Wing Aura",
    "썬더볼트phoenixwing 오라"
  ],
  "雷霆宙斯": [
    "Thunderbolt Zeus",
    "썬더볼트제우스"
  ],
  "雷霆爆烈 V1": [
    "Thunderbolt Burst V1",
    "썬더볼트버스트 V1"
  ],
  "雷霆爆烈 V1卡片": [
    "Thunderbolt Burst V1 Card",
    "썬더볼트버스트 V1 카드"
  ],
  "雷霆爆烈 迅": [
    "Thunderbolt Burst XUN",
    "썬더볼트버스트 XUN"
  ],
  "雷霆碰碰宝石": [
    "Thunderbolt Bumper Gem",
    "썬더볼트 범퍼 보석"
  ],
  "雷霆碰碰车 Z7+": [
    "Thunderbolt Bumper Car Z7+",
    "썬더볼트BUMPER CAR Z7+"
  ],
  "雷震子": [
    "Lei Zhenzi",
    "뇌진자"
  ],
  "雷震子假面护目镜": [
    "Lei Zhenzi Mask Goggles",
    "뇌진자 마스크 고글"
  ],
  "雷震子气球": [
    "Lei Zhenzi Balloon",
    "뇌진자 풍선"
  ],
  "雷震子羽毛印迹": [
    "Lei Zhenzi Feather Skid Mark",
    "뇌진자Feather스키드 마크"
  ],
  "雷震子翅膀炫光": [
    "Lei Zhenzi Wings Aura",
    "뇌진자날개 오라"
  ],
  "霓虹灯头饰": [
    "Neon Headband",
    "네온사인 머리띠"
  ],
  "霓虹灯手杖": [
    "Neon Cane",
    "네온사인 지팡이"
  ],
  "露米与贝蒂炫光": [
    "Lumi and Betty Aura",
    "루미 그리고 베티 오라"
  ],
  "露米的可疑包裹": [
    "Lumi’s suspicious package",
    "루미의 수상한 소포"
  ],
  "露西": [
    "Lucy",
    "루시"
  ],
  "露西头饰": [
    "Lucy Headband",
    "루시 머리띠"
  ],
  "露西气球": [
    "Lucy Balloon",
    "루시 풍선"
  ],
  "霹雳弹头饰": [
    "Thunderbolt Headband",
    "Thunderbolt 머리띠"
  ],
  "霹雳弹手杖": [
    "Thunderbolt Cane",
    "Thunderbolt 지팡이"
  ],
  "霹雳弹气球": [
    "Thunderball Balloon",
    "썬더볼트 풍선"
  ],
  "霹雳炫光": [
    "Thunderbolt Aura",
    "벼락 오라"
  ],
  "青团便当": [
    "Qingtuan Bento",
    "칭투안 도시락"
  ],
  "青年蝴蝶结头饰": [
    "Youth Bow Headband",
    "청년 리본 머리띠"
  ],
  "青春期鲤鱼": [
    "Adolescent Carp",
    "어린 잉어"
  ],
  "青棕箱": [
    "Green Brown Box",
    "녹색 갈색 상자"
  ],
  "青海888车牌": [
    "Qinghai 888 license plate",
    "칭하이 888 번호판"
  ],
  "青石": [
    "Bluestone",
    "블루스톤"
  ],
  "青绿宝宝": [
    "Green Bazzi",
    "그린배찌"
  ],
  "青绿海盗船长": [
    "Green Captain Lodumani",
    "그린 로두마니 선장"
  ],
  "青绿色升级礼盒": [
    "Teal Green Upgrade Gift Box",
    "틸 그린 업그레이드 선물 상자"
  ],
  "青绿色升级箱": [
    "Teal Green Upgrade Box",
    "틸 그린 업그레이드 상자"
  ],
  "青绿色喷漆": [
    "Teal Paint",
    "청록 페인트"
  ],
  "青绿色染色剂": [
    "Teal Green Dye",
    "청록 염색약"
  ],
  "青色迷你雯雯": [
    "Cyan Mini Wenwen",
    "시안 미니 원원"
  ],
  "青色雯雯梳妆盒": [
    "Cyan Wenwen Dressing Box",
    "시안 원원 드레싱 박스"
  ],
  "青草叶手杖": [
    "Green Grass Leaf Cane",
    "푸른 풀잎 지팡이"
  ],
  "青蛙王子": [
    "The Frog Prince",
    "개구리 왕자"
  ],
  "青蛙蕾蕾": [
    "Frog Lei Lei",
    "개구리 레이 레이"
  ],
  "青蛙雨伞气球": [
    "Frog Umbrella Balloon",
    "개구리 우산 풍선"
  ],
  "青蜂SR": [
    "Green Bee SR",
    "그린비 SR"
  ],
  "青铜像素礼盒": [
    "Bronze Pixel Gift Box",
    "청동 픽셀 선물 상자"
  ],
  "青马": [
    "Qingma",
    "칭마"
  ],
  "青龙": [
    "Qinglong",
    "칭롱"
  ],
  "青龙偃月刀": [
    "Qinglong Yanyue Sword",
    "청룡 연월검"
  ],
  "青龙偃月刀头饰": [
    "Qinglong Yanyue Sword Headband",
    "청룡언월도 머리띠"
  ],
  "青龙偃月刀碎片": [
    "Qinglong Yanyue Knife Fragment",
    "청룡 연월 칼 조각"
  ],
  "青龙炫光": [
    "Azure Dragon Aura",
    "청룡 오라"
  ],
  "面具杰森": [
    "Mask Jason",
    "마스크 제이슨"
  ],
  "面包圈头饰": [
    "Bagel Headband",
    "도넛 머리띠"
  ],
  "面包圈气球": [
    "Doughnut Balloon",
    "도넛 풍선"
  ],
  "革宝石": [
    "Leather Gem",
    "가죽 보석"
  ],
  "革新进化宝石": [
    "Innovation Evolution Gem",
    "혁신 진화 보석"
  ],
  "革新进化气球": [
    "Innovation and Evolution Balloon",
    "혁신과 진화 풍선"
  ],
  "鞭炮手杖": [
    "Firecracker Cane",
    "폭죽 지팡이"
  ],
  "韦德豪斯 9": [
    "Wadehouse 9",
    "웨이드하우스 9"
  ],
  "音响气球": [
    "Audio Balloon",
    "오디오 풍선"
  ],
  "音律 V1": [
    "Rhythm V1",
    "리듬 V1"
  ],
  "音律 X": [
    "Tune X",
    "튠 X"
  ],
  "音律 X卡片": [
    "Rhythm X Card",
    "리듬X 카드"
  ],
  "音律 迅": [
    "Rhythm XUN",
    "리듬 XUN"
  ],
  "音符宝石": [
    "Music Note Gem",
    "음악 노트 보석"
  ],
  "音符气球": [
    "Music Note Balloon",
    "음표 풍선"
  ],
  "音符炫光": [
    "Music Note Aura",
    "음표 오라"
  ],
  "音符盒": [
    "Note Block",
    "노트 블록"
  ],
  "音速 9": [
    "Sonic 9",
    "소닉 9"
  ],
  "顶级旋风升级箱": [
    "Top Cyclone Upgrade Box",
    "탑 사이클론 업그레이드 상자"
  ],
  "顽皮大头狗": [
    "Naughty big-headed dog",
    "장난꾸러기 큰 머리 개"
  ],
  "顽皮宝宝宝石": [
    "Naughty Bazzi Gem",
    "장난꾸러기 배찌 보석"
  ],
  "顽皮熊": [
    "Naughty Bear",
    "장난꾸러기 곰"
  ],
  "顽皮熊妈妈": [
    "Naughty Mama Bear",
    "장난꾸러기 엄마곰"
  ],
  "预设槽开启券": [
    "Default slot opening ticket",
    "기본 슬롯 오픈권"
  ],
  "领袖黑杰克": [
    "Leader Black Jack",
    "리더블랙잭"
  ],
  "颜料头饰": [
    "Pigment Headband",
    "물감 머리띠"
  ],
  "风之火狐": [
    "Wind Fire Fox",
    "윈드 파이어 폭스"
  ],
  "风之火狐气球": [
    "Wind Firefox Balloon",
    "바람불여우 풍선"
  ],
  "风之秘石": [
    "Secret Stone of Wind",
    "바람의비석"
  ],
  "风之锦囊": [
    "Tips of Wind",
    "바람의 팁"
  ],
  "风刃": [
    "Wind Blade",
    "윈드 블레이드"
  ],
  "风刃 9": [
    "Wind Blade 9",
    "윈드 블레이드 9"
  ],
  "风刃 HT": [
    "Wind Blade HT",
    "윈드 블레이드 HT"
  ],
  "风刃 HT+": [
    "Wind Blade HT+",
    "윈드 블레이드 HT+"
  ],
  "风刃 V1": [
    "Wind Blade V1",
    "윈드 블레이드 V1"
  ],
  "风刃 V1卡片": [
    "Wind Blade V1 Card",
    "윈드 블레이드 V1 카드"
  ],
  "风刃 X": [
    "Wind Blade X",
    "윈드 블레이드 X"
  ],
  "风刃 X SE": [
    "Wind Blade X SE",
    "윈드 블레이드 X SE"
  ],
  "风刃 Z7": [
    "Wind Blade Z7",
    "윈드 블레이드 Z7"
  ],
  "风刃HT+气球": [
    "Wind Blade HT+Balloon",
    "윈드블레이드 HT+풍선"
  ],
  "风宝石": [
    "Wind Gem",
    "바람의 보석"
  ],
  "风火印迹": [
    "Wind and Fire Skid Mark",
    "풍화 스키드 마크"
  ],
  "风火轮 迅": [
    "Hot Wheels XUN",
    "핫휠 XUN"
  ],
  "风精灵气球": [
    "Wind Elf Balloon",
    "바람요정 풍선"
  ],
  "风翼 9": [
    "Wind Wing 9",
    "윈드윙 9"
  ],
  "风翼 HT 中国红": [
    "Wind Wing HT Chinese Red",
    "윈드윙 HT 차이니즈 레드"
  ],
  "风翼 HT黄金版": [
    "Wind Wing HT Gold Edition",
    "윈드 윙 HT 골드 에디션"
  ],
  "风翼 V1": [
    "Wind Wing V1",
    "윈드 윙 V1"
  ],
  "风翼 X": [
    "Wind Wings X",
    "바람 날개 X"
  ],
  "风翼 X箱": [
    "Wind Wing X Box",
    "윈드윙 X 박스"
  ],
  "风翼 Z7墨金版": [
    "Fengyi Z7 Black Gold Edition",
    "Fengyi Z7 블랙 골드 에디션"
  ],
  "风翼 Z7引擎": [
    "Wind Wing Z7 Engine",
    "윈드 윙 Z7 엔진"
  ],
  "风翼 Z7车体": [
    "Wind Wing Z7 body",
    "윈드윙 Z7 바디"
  ],
  "风翼 Z7轮胎": [
    "Wind Wing Z7 Tire",
    "윈드 윙 Z7 타이어"
  ],
  "风翼 Z7黄金版": [
    "Fengyi Z7 Gold Edition",
    "Fengyi Z7 골드 에디션"
  ],
  "风翼中国红无限券": [
    "Fengyi China Red Unlimited Coupon",
    "Fengyi 차이나 레드 무제한 쿠폰"
  ],
  "风能风扇头饰": [
    "Wind Energy Fan Headband",
    "풍력선풍기 머리띠"
  ],
  "风车头饰": [
    "Windmill Headband",
    "풍차 머리띠"
  ],
  "风车宝石": [
    "Windmill Gem",
    "풍차 보석"
  ],
  "风雷黄金棍手杖": [
    "Wind and Thunder Golden Stick Cane",
    "바람과 천둥 황금막대기"
  ],
  "飓风 PLZ7": [
    "Hurricane PLZ7",
    "허리케인 PLZ7"
  ],
  "飓风 Z7": [
    "Hurricane Z7",
    "허리케인 Z7"
  ],
  "飓风 Z7+": [
    "Hurricane Z7+",
    "허리케인 Z7+"
  ],
  "飓风SR": [
    "Hurricane SR",
    "허리케인 SR"
  ],
  "飘移气球": [
    "Drift Balloon",
    "드리프트 풍선"
  ],
  "飛鏢": [
    "Darts",
    "다트"
  ],
  "飞碟头饰": [
    "UFO Headband",
    "UFO 머리띠"
  ],
  "飞碟手杖": [
    "UFO Cane",
    "UFO 지팡이"
  ],
  "飞碟车 9 LE": [
    "UFO CAR 9 LE",
    "UFO 자동차 9 LE"
  ],
  "飞碟车 R4": [
    "UFO car R4",
    "UFO 자동차 R4"
  ],
  "飞碟车 Z7": [
    "UFO Car Z7",
    "UFO 자동차 Z7"
  ],
  "飞行 20": [
    "Flight 20",
    "20편"
  ],
  "飞行书本": [
    "Flying Book",
    "플라잉북"
  ],
  "飞行乾坤圈": [
    "Flying Universe Circle",
    "플라잉 유니버스 서클"
  ],
  "飞行光明骑士": [
    "Flying Light Knight",
    "플라잉 라이트기사"
  ],
  "飞行兔 Z7": [
    "Flying Rabbit Z7",
    "날아다니는 토끼 Z7"
  ],
  "飞行兔子玩偶": [
    "Flying Rabbit Doll",
    "날아다니는 토끼 인형"
  ],
  "飞行包子骑士": [
    "Flying Bun Knight",
    "날아다니는 빵기사"
  ],
  "飞行卡龙": [
    "Flying Caron",
    "날아다니는 카론"
  ],
  "飞行双子座": [
    "Flying Gemini",
    "플라잉 쌍둥이자리"
  ],
  "飞行双鱼座": [
    "Flying Pisces",
    "날아다니는 물고기자리"
  ],
  "飞行发条炸弹": [
    "Flying Clockwork Bomb",
    "날아다니는 시계태엽 폭탄"
  ],
  "飞行古代君主": [
    "Flying Ancient Monarch",
    "날아다니는 고대 군주"
  ],
  "飞行员太阳镜": [
    "Aviator Sunglasses",
    "에비에이터 선글라스"
  ],
  "飞行喜鹊": [
    "Flying Magpie",
    "날아다니는 까치"
  ],
  "飞行国庆花灯": [
    "Flying National Day Lanterns",
    "국경일 등불 날리기"
  ],
  "飞行埃尔塔": [
    "Flying El Tower",
    "플라잉엘타워"
  ],
  "飞行处女座": [
    "Flying Virgo",
    "플라잉 처녀자리"
  ],
  "飞行天秤座": [
    "Flying Libra",
    "플라잉 천칭자리"
  ],
  "飞行天蝎座": [
    "Flying Scorpio",
    "날아다니는 전갈자리"
  ],
  "飞行孙子兵法": [
    "Flying Art of War",
    "비행기술"
  ],
  "飞行宠物兑换券": [
    "Flying Pet Voucher",
    "플라잉 펫 바우처"
  ],
  "飞行宠物齿轮": [
    "Flying Pet Gear",
    "날아다니는 애완동물 기어"
  ],
  "飞行导弹天使": [
    "Flying Missile Angel",
    "비행 미사일 천사"
  ],
  "飞行导弹恶魔": [
    "Flying Missile Demon",
    "비행 미사일 악마"
  ],
  "飞行导弹深红": [
    "Flying Missile Crimson",
    "비행 미사일 크림슨"
  ],
  "飞行导弹碧蓝": [
    "Flying Missile Azure",
    "비행 미사일 하늘빛"
  ],
  "飞行导弹钻石": [
    "Flying Missile Diamond",
    "비행 미사일 다이아몬드"
  ],
  "飞行射手座": [
    "Flying Sagittarius",
    "날아다니는 궁수자리"
  ],
  "飞行小火龙": [
    "Flying Charmander",
    "플라잉 챠맨더"
  ],
  "飞行小蓝龙": [
    "Flying Little Blue Dragon",
    "날아다니는 작은 청룡"
  ],
  "飞行巨兽": [
    "Flying Behemoth",
    "날아다니는 베헤모스"
  ],
  "飞行巨大导弹": [
    "Flying huge missile",
    "비행하는 거대한 미사일"
  ],
  "飞行巨蟹座": [
    "Flying Cancer",
    "비행 암"
  ],
  "飞行庆生面": [
    "Flying Birthday Noodles",
    "날아다니는 생일 국수"
  ],
  "飞行恶魔": [
    "Flying Demon",
    "날아다니는 악마"
  ],
  "飞行摩比": [
    "Flying Mobi",
    "플라잉모비"
  ],
  "飞行摩羯座": [
    "Flying Capricorn",
    "날아다니는 염소자리"
  ],
  "飞行播放器": [
    "Flight Player",
    "비행 플레이어"
  ],
  "飞行暗影": [
    "Flying Shadow",
    "날아다니는 그림자"
  ],
  "飞行暗影气球": [
    "Flying Shadow Balloon",
    "날아다니는 그림자 풍선"
  ],
  "飞行暗黑之眼": [
    "Flying Dark Eye",
    "날아다니는 검은 눈"
  ],
  "飞行机器人巴尼": [
    "Flying Robot Barney",
    "비행 로봇 바니"
  ],
  "飞行机械赤龙": [
    "Flying Mechanical Red Dragon",
    "비행 기계 레드 드래곤"
  ],
  "飞行机械青龙": [
    "Flying Machine Qinglong",
    "비행기 청룡"
  ],
  "飞行比恩宝宝": [
    "Flying Baby Bean",
    "날아다니는 아기 빈"
  ],
  "飞行水瓶座": [
    "Flying Aquarius",
    "날아다니는 물병자리"
  ],
  "飞行海盗船": [
    "Flying Pirate Ship",
    "하늘을 나는 해적선"
  ],
  "飞行游侠": [
    "Flying Ranger",
    "플라잉 레인저"
  ],
  "飞行爆竹": [
    "Flying Firecracker",
    "날아다니는 폭죽"
  ],
  "飞行爱心石": [
    "Flying Heart Stone",
    "플라잉하트돌"
  ],
  "飞行狮子座": [
    "Flying Leo",
    "플라잉레오"
  ],
  "飞行猪 Z7": [
    "Flying Pig Z7",
    "날으는 돼지 Z7"
  ],
  "飞行疾影": [
    "Flying Shadow",
    "날아다니는 그림자"
  ],
  "飞行白羊座": [
    "Flying Aries",
    "날아다니는 양자리"
  ],
  "飞行白蛇": [
    "Flying White Snake",
    "날아다니는 흰뱀"
  ],
  "飞行白雪人": [
    "Flying Yeti",
    "플라잉예티"
  ],
  "飞行竞速卷轴": [
    "Flying Racing Scroll",
    "비행 경주 스크롤"
  ],
  "飞行竹片": [
    "Flying Bamboo Chips",
    "날아다니는 대나무 칩"
  ],
  "飞行粽子熊猫": [
    "Flying Zongzi Panda",
    "날아다니는 종지판다"
  ],
  "飞行纸鸢": [
    "Flying Paper Kite",
    "날아다니는 종이 연"
  ],
  "飞行船锚": [
    "Flying Anchor",
    "날아다니는 닻"
  ],
  "飞行船锚气球": [
    "Flying Anchor Balloon",
    "날아다니는 닻 풍선"
  ],
  "飞行花灯": [
    "Flying Lantern",
    "비행등불"
  ],
  "飞行茱萸红香包": [
    "Flying Dogwood Red Sachet",
    "플라잉 도그우드 레드 향주머니"
  ],
  "飞行茱萸绿香包": [
    "Flying Dogwood Green Sachet",
    "플라잉 도그우드 그린 향낭"
  ],
  "飞行萌竹熊猫": [
    "Flying Cute Bamboo Panda",
    "날아다니는 귀여운 대나무 판다"
  ],
  "飞行葫芦瓶": [
    "Flying Gourd Bottle",
    "날아다니는 조롱박 병"
  ],
  "飞行蜜蜂": [
    "Flying Bee",
    "날아다니는 벌"
  ],
  "飞行许愿精灵宝宝": [
    "Flying Wish Fairy Baby",
    "날아다니는 아기 소원 요정"
  ],
  "飞行豆豆蛙": [
    "Flying Beanie Frog",
    "날아다니는 비니개구리"
  ],
  "飞行贝蒂": [
    "Flying Betty",
    "플라잉베티"
  ],
  "飞行道具卷轴": [
    "Flying Prop Scroll",
    "비행 소품 스크롤"
  ],
  "飞行金戒指": [
    "Flying Gold Ring",
    "하늘을 나는 금반지"
  ],
  "飞行金牛座": [
    "Flying Taurus",
    "날아다니는 황소자리"
  ],
  "飞行银月剑": [
    "Flying Silver Moon Sword",
    "날아다니는 은월검"
  ],
  "飞行阴阳镜": [
    "Flying Yin-Yang Mirror",
    "날아다니는 음양거울"
  ],
  "飞行青蛇": [
    "Flying Green Snake",
    "날아다니는 녹색뱀"
  ],
  "飞行音符": [
    "Flying Notes",
    "플라잉 노트"
  ],
  "飞行飞龙刀": [
    "Flying Dragon Knife",
    "플라잉 드래곤 나이프"
  ],
  "飞行骷髅骑兵": [
    "Flying Skeleton Cavalry",
    "비행 해골 기병"
  ],
  "飞行鲲鹏": [
    "Flying Kunpeng",
    "Flight곤붕"
  ],
  "飞行鲸鱼": [
    "Flying Whale",
    "날아다니는 고래"
  ],
  "飞行黑色甲虫": [
    "Flying Black Beetle",
    "나는 검은 딱정벌레"
  ],
  "飞行黑骑士": [
    "Flying Black Knight",
    "플라잉 블랙기사"
  ],
  "飞行龙之宝玉": [
    "Flying Dragon Jewel",
    "플라잉용의 보옥"
  ],
  "飞行龙珠": [
    "Flying Dragon Ball",
    "비행 드래곤볼"
  ],
  "飞龙刀 9": [
    "Flying Dragon Knife 9",
    "비룡칼 9"
  ],
  "飞龙刀 9 手杖": [
    "Flying Dragon Knife 9 Cane",
    "비룡도 9 지팡이"
  ],
  "飞龙刀 9 气球": [
    "Flying Dragon Blade 9 Balloon",
    "플라잉 드래곤 블레이드 9 풍선"
  ],
  "飞龙刀 9 炫光": [
    "Flying Dragon Blade 9 Aura",
    "플라잉 드래곤 블레이드 9 오라"
  ],
  "飞龙刀头饰": [
    "Feilong Dao Headband",
    "Feilong Knife 머리띠"
  ],
  "飞龙刀宝石": [
    "Flying Dragon Blade Gem",
    "플라잉 드래곤 블레이드 젬"
  ],
  "餐盘宠物": [
    "Plate Pet",
    "플레이트 펫"
  ],
  "饥饿的魔鬼鱼": [
    "Hungry Manta Ray",
    "배고픈 만타레이"
  ],
  "饺子气球": [
    "Dumpling Balloon",
    "만두 풍선"
  ],
  "香槟气球": [
    "Champagne Balloon",
    "샴페인 풍선"
  ],
  "香瓜气球": [
    "Melon Balloon",
    "멜론 풍선"
  ],
  "香甜青团": [
    "Sweet Green Tuan",
    "달콤한 녹색 투안"
  ],
  "香甜青团叶": [
    "Sweet green dumpling leaves",
    "달콤한 녹색 만두잎"
  ],
  "香甜青团篮筐": [
    "Sweet Youth League Basket",
    "달콤한 청년 리그 바구니"
  ],
  "香甜青团篮筐气球": [
    "Sweet Youth League Basketball Balloon",
    "달콤한 청년동맹 바구니 풍선"
  ],
  "香草喷漆": [
    "Vanilla Paint",
    "바닐라 페인트"
  ],
  "香草染色剂": [
    "Vanilla Dye",
    "바닐라 염색약"
  ],
  "香蕉 9": [
    "Banana 9",
    "바나나 9"
  ],
  "香蕉头饰": [
    "Banana Headband",
    "바나나 머리띠"
  ],
  "香蕉宝石": [
    "Banana Gem",
    "바나나 보석"
  ],
  "香蕉气球": [
    "Banana Balloon",
    "바나나 풍선"
  ],
  "马上有元宝": [
    "Ingot will be available soon",
    "잉곳은 곧 출시될 예정입니다."
  ],
  "马上有钱": [
    "Get rich immediately",
    "즉시 부자가 되세요"
  ],
  "马卡龙气球": [
    "Macaron Balloon",
    "마카롱 풍선"
  ],
  "马拉松 9": [
    "Marathon 9",
    "마라톤 9"
  ],
  "马拉松 9 LE": [
    "Marathon 9 LE",
    "마라톤 9 LE"
  ],
  "马拉松 9（网吧）": [
    "Marathon 9 (Internet Cafe)",
    "마라톤 9 (인터넷 카페)"
  ],
  "马拉松 C1": [
    "Marathon C1",
    "마라톤 C1"
  ],
  "马拉松 E2": [
    "Marathon E2",
    "마라톤 E2"
  ],
  "马拉松 G3": [
    "Marathon G3",
    "마라톤 G3"
  ],
  "马拉松 HT": [
    "Marathon HT",
    "마라톤 HT"
  ],
  "马拉松 HT+": [
    "Marathon HT+",
    "마라톤 HT+"
  ],
  "马拉松 HT+ Black H": [
    "Marathon HT+ Black H",
    "마라톤 HT+ 블랙 H"
  ],
  "马拉松 HT+ White C": [
    "Marathon HT+ White C",
    "마라톤 HT+ 화이트 C"
  ],
  "马拉松 HT-S": [
    "Marathon HT-S",
    "마라톤 HT-S"
  ],
  "马拉松 R4": [
    "Marathon R4",
    "마라톤 R4"
  ],
  "马拉松 SRX V1": [
    "Marathon SRX V1",
    "마라톤 SRX V1"
  ],
  "马拉松 SRX V1卡片": [
    "Marathon SRX V1 Card",
    "마라톤 SRX V1 카드"
  ],
  "马拉松 V1": [
    "Marathon V1",
    "마라톤 V1"
  ],
  "马拉松 V1卡片": [
    "Marathon V1 Card",
    "마라톤 V1 카드"
  ],
  "马拉松 X": [
    "Marathon X",
    "마라톤 X"
  ],
  "马拉松 X手杖": [
    "Marathon X Cane",
    "마라톤 X 지팡이"
  ],
  "马拉松 X气球": [
    "Marathon X Balloon",
    "마라톤 X 풍선"
  ],
  "马拉松 X箱": [
    "Marathon X Box",
    "마라톤 X 박스"
  ],
  "马拉松 Z7": [
    "Marathon Z7",
    "마라톤 Z7"
  ],
  "马拉松 迅": [
    "Marathon XUN",
    "마라톤 XUN"
  ],
  "马拉松PRO": [
    "Marathon PRO",
    "마라톤PRO"
  ],
  "马拉松SR": [
    "Marathon SR",
    "마라톤SR"
  ],
  "马拉松Z7-LE": [
    "Marathon Z7-LE",
    "마라톤Z7-LE"
  ],
  "马拉松气球": [
    "Marathon Balloon",
    "마라톤 풍선"
  ],
  "马拉松里程卡": [
    "Marathon Mileage Card",
    "마라톤마일리지 카드"
  ],
  "马格南 9": [
    "Magnum 9",
    "매그넘 9"
  ],
  "马格南 9（网吧）": [
    "Magnum 9 (Internet Cafe)",
    "매그넘 9 (인터넷 카페)"
  ],
  "马桶 9": [
    "Toilet 9",
    "화장실 9"
  ],
  "马桶刷": [
    "Toilet Brush",
    "화장실 솔"
  ],
  "马桶升级工具箱": [
    "Toilet Upgrade Kit",
    "화장실 업그레이드 키트"
  ],
  "马桶头饰": [
    "Toilet Headband",
    "변기 머리띠"
  ],
  "马桶守护神": [
    "Patron Saint of Toilet",
    "화장실 수호성인"
  ],
  "马桶橛子头饰": [
    "Toilet peg Headband",
    "변기 뚫어뻥 머리띠"
  ],
  "马桶气球": [
    "Toilet Balloon",
    "화장실 풍선"
  ],
  "马桶精灵": [
    "Toilet Genie",
    "화장실 지니"
  ],
  "马桶精灵 9": [
    "Toilet Elf 9",
    "화장실요정 9"
  ],
  "马桶精灵无限券": [
    "Toilet Elf Unlimited Coupon",
    "화장실요정 무제한 쿠폰"
  ],
  "马桶超人": [
    "Toilet Superman",
    "화장실 슈퍼맨"
  ],
  "马桶车": [
    "Toilet Cart",
    "화장실 카트"
  ],
  "马桶车 HT": [
    "Toilet Cart HT",
    "화장실 카트HT"
  ],
  "马桶车 V1": [
    "Toilet Cart V1",
    "화장실 카트 V1"
  ],
  "马桶车 V1卡片": [
    "Toilet Cart V1 Card",
    "화장실 카트 V1 카드"
  ],
  "马桶车 X": [
    "Toilet Cart X",
    "화장실 카트X"
  ],
  "马桶车 X头饰": [
    "Toilet Cart X Headband",
    "화장실카트 X 머리띠"
  ],
  "马桶车 X手杖": [
    "Toilet Cart X Cane",
    "화장실카트 X 지팡이"
  ],
  "马桶车 Z7": [
    "Toilet Cart Z7",
    "화장실 카트 Z7"
  ],
  "马桶车HT无限券": [
    "Toilet Car HT Unlimited Coupon",
    "화장실 차량 HT 무제한 쿠폰"
  ],
  "马桶车Z7延长券": [
    "Toilet Cart Z7 Extension Coupon",
    "화장실 카트 Z7 연장 쿠폰"
  ],
  "马桶车Z7无限券": [
    "Toilet Cart Z7 Unlimited Coupon",
    "화장실 카트 Z7 무제한 쿠폰"
  ],
  "马猴嘲讽气球": [
    "Mahou taunts Balloon",
    "마호가 풍선을 조롱합니다"
  ],
  "马猴潮潮": [
    "Horse Chaochao",
    "말 차오차오"
  ],
  "马笠宝石": [
    "Ma Li Gem",
    "마 리 젬"
  ],
  "马赫": [
    "Mach",
    "마하"
  ],
  "马赫之翼炫光": [
    "Mach Wings Aura",
    "마하의 날개 오라"
  ],
  "马赫气球": [
    "Mach Balloon",
    "마하 풍선"
  ],
  "马蹄印迹": [
    "Horse Shoe Skid Mark",
    "말발굽 스키드 마크"
  ],
  "马蹄铁宝石": [
    "Horseshoe Gem",
    "말굽 보석"
  ],
  "驯鹿 9": [
    "Reindeer 9",
    "순록 9"
  ],
  "驯鹿 Z7+": [
    "Reindeer Z7+",
    "순록 Z7+"
  ],
  "驯鹿 迅": [
    "Reindeer XUN",
    "순록 XUN"
  ],
  "驯鹿升级包": [
    "Reindeer Upgrade Pack",
    "순록 업그레이드 팩"
  ],
  "驯鹿宝宝": [
    "Reindeer Bazzi",
    "순록배찌"
  ],
  "驯鹿宝石": [
    "Reindeer Gem",
    "순록 보석"
  ],
  "驯鹿角头饰": [
    "Reindeer Antler Headband",
    "순록 뿔 머리띠"
  ],
  "驯鹿车SR冰晶版": [
    "Reindeer Cart SR Ice Crystal Version",
    "순록 카트 SR 얼음 결정 버전"
  ],
  "骑士雯雯": [
    "Knight Wenwen",
    "기사원원"
  ],
  "骨肉相连头饰": [
    "Both flesh and blood Headband",
    "살과 피의 띠 머리띠"
  ],
  "骰子兑换券": [
    "Dice Exchange Coupon",
    "주사위 교환권"
  ],
  "骰子头饰": [
    "Dice Headband",
    "Dice 머리띠"
  ],
  "骷髅手头饰": [
    "Skeleton Hand Headband",
    "해골손 머리띠"
  ],
  "骷髅护目镜": [
    "Skeleton Goggles",
    "스켈레톤 고글"
  ],
  "骷髅法师气球": [
    "Skeleton Mage Balloon",
    "해골 마법사 풍선"
  ],
  "骷髅海盗护目镜": [
    "Skeleton Pirate Goggles",
    "스켈레톤해적 고글"
  ],
  "骷髅炫光": [
    "Skeleton Aura",
    "스켈레톤 오라"
  ],
  "骷髅装宝宝": [
    "Bazzi in skull outfit",
    "해골옷배찌"
  ],
  "骷髅车牌": [
    "Skull License Plate",
    "해골 번호판"
  ],
  "骷髅骑兵 9": [
    "Skeleton Cavalry 9",
    "해골 기병 9"
  ],
  "骷髅骑兵 V1": [
    "Skeleton Cavalry V1",
    "스켈레톤 기병 V1"
  ],
  "高科技护目镜": [
    "High Tech Goggles",
    "첨단기술 고글"
  ],
  "高级3.6.9车辆齿轮": [
    "Advanced 3.6.9 Vehicle Gear",
    "고급 3.6.9 차량 기어"
  ],
  "高级冶炼宝石": [
    "Advanced Smelted Gem",
    "고급 제련 보석"
  ],
  "高级冶炼箱": [
    "Advanced Smelting Box",
    "고급 제련 상자"
  ],
  "高级合金 迅": [
    "Advanced Solid XUN",
    "고급 솔리드 XUN"
  ],
  "高级尖锋 迅": [
    "Advanced Saber XUN",
    "고급세이버 XUN"
  ],
  "高级棉花糖 迅": [
    "Advanced Cotton XUN",
    "고급 산호 XUN"
  ],
  "高级爆烈 迅": [
    "Advanced Burst XUN",
    "고급버스트 XUN"
  ],
  "高级端午礼盒": [
    "Premium Dragon Boat Festival Gift Box",
    "프리미엄 단오절 선물 상자"
  ],
  "高级等离子 迅": [
    "Advanced Plasma XUN",
    "고급 플라즈마 XUN"
  ],
  "高级车神宝箱": [
    "Advanced Car God Treasure Box",
    "고급 자동차 신의 보물상자"
  ],
  "高级车辆兑换券": [
    "Premium vehicle redemption coupon",
    "프리미엄 차량 교환 쿠폰"
  ],
  "高级车辆礼盒": [
    "Premium vehicle gift box",
    "프리미엄 차량 선물 상자"
  ],
  "高级部件 V1": [
    "Advanced Parts V1",
    "고급 부품 V1"
  ],
  "高级锅铲手杖": [
    "Premium Spatula Cane",
    "고급 뒤집개 지팡이"
  ],
  "高级马拉松 迅": [
    "Advanced Marathon XUN",
    "고급마라톤 XUN"
  ],
  "高级鱼竿": [
    "Advanced Fishing Rod",
    "프리미엄낚시대"
  ],
  "高级黄金兑换券": [
    "Premium Gold Exchange Voucher",
    "프리미엄 골드 교환권"
  ],
  "高级黄金齿轮": [
    "Advanced Golden Gear",
    "고급 골든 기어"
  ],
  "高级黑色齿轮": [
    "Premium Black Gear",
    "프리미엄 블랙 기어"
  ],
  "高考祈愿气球": [
    "College Entrance Examination Prayer Balloon",
    "대학입시기도 풍선"
  ],
  "高迪奥斯服饰": [
    "Gordios Clothing",
    "고르디우스의류"
  ],
  "高迪奥斯气球": [
    "Gordios Balloon",
    "고르디우스 풍선"
  ],
  "高迪奥斯石像": [
    "Gordios Stone Statue",
    "고르디우스석상"
  ],
  "高迪奥斯金币": [
    "Gordios Lucci",
    "고르디우스루찌"
  ],
  "高迪奥斯金牌": [
    "Gordios Gold Medal",
    "고르디우스금메달"
  ],
  "高铁炫光": [
    "High-speed rail Aura",
    "고속철도 오라"
  ],
  "高音手杖": [
    "Treble Cane",
    "높은음 지팡이"
  ],
  "鬼娃 9": [
    "Ghost 9",
    "고스트 9"
  ],
  "鬼娃新娘气球": [
    "Ghost Bride Balloon",
    "유령신부 풍선"
  ],
  "鬼娃的新娘": [
    "The Ghost Baby’s Bride",
    "유령 아기의 신부"
  ],
  "鬼泣车牌": [
    "Devil May Cry license plate",
    "데빌 메이 크라이 번호판"
  ],
  "鬼火 V1": [
    "Wisp V1",
    "위습 V1"
  ],
  "鬼火 V1卡片": [
    "Wisp V1 Card",
    "Wisp V1 카드"
  ],
  "鬼火宝石": [
    "Wisp Gem",
    "위습 보석"
  ],
  "鬼火手杖": [
    "Wisp Cane",
    "도깨비불 지팡이"
  ],
  "鬼魅篝火炫光": [
    "Ghostly Bonfire Aura",
    "유령의 모닥불 오라"
  ],
  "魅影敞篷跑车": [
    "Phantom Roadster",
    "팬텀 로드스터"
  ],
  "魔力花篮车 R4": [
    "Magic flower basket R4",
    "마법의 꽃바구니 R4"
  ],
  "魔力花篮车 V1": [
    "Magic flower basket V1",
    "마법의 꽃바구니 V1"
  ],
  "魔力花篮车 X": [
    "Magic flower basket X",
    "마법의 꽃바구니 X"
  ],
  "魔女扫把 9": [
    "Witch Broom 9",
    "마녀 빗자루 9"
  ],
  "魔女扫把 迅": [
    "Witch Broom XUN",
    "마녀 빗자루 XUN"
  ],
  "魔女雨伞头饰": [
    "Witch Umbrella Headband",
    "마녀우산 머리띠"
  ],
  "魔幻水晶": [
    "Magic Crystal",
    "마법의 수정"
  ],
  "魔怪 9": [
    "Monster 9",
    "몬스터 9"
  ],
  "魔怪 9 W": [
    "Monster 9 W",
    "몬스터 9W"
  ],
  "魔怪 HT+": [
    "Monster HT+",
    "몬스터HT+"
  ],
  "魔怪 HT+ LE": [
    "Monster HT+ LE",
    "몬스터 HT+ LE"
  ],
  "魔怪 HT+ W": [
    "Monster HT+ W",
    "몬스터 HT+ W"
  ],
  "魔怪 HT+升级部件": [
    "Monster HT+ Upgrade Parts",
    "몬스터 HT+ 업그레이드 부품"
  ],
  "魔怪 HT+气球": [
    "Monster HT+Balloon",
    "몬스터HT+풍선"
  ],
  "魔怪 HT+纪念版": [
    "Monster HT+ Commemorative Edition",
    "몬스터 HT+ 기념 에디션"
  ],
  "魔怪 HT+黄金版": [
    "Monster HT+Gold Edition",
    "몬스터 HT+골드 에디션"
  ],
  "魔怪 PRO-W型": [
    "Monster PRO-W type",
    "몬스터 PRO-W형"
  ],
  "魔怪 V1": [
    "Monster V1",
    "몬스터 V1"
  ],
  "魔怪 X": [
    "Monster X",
    "몬스터 X"
  ],
  "魔怪 X LE": [
    "Monster X LE",
    "몬스터 X LE"
  ],
  "魔怪 X LE卡片": [
    "Monster X LE Card",
    "몬스터 X LE 카드"
  ],
  "魔怪 Z7": [
    "Monster Z7",
    "몬스터 Z7"
  ],
  "魔怪 Z7+黄金版": [
    "Mokai Z7+ Gold Edition",
    "모카이 Z7+ 골드 에디션"
  ],
  "魔怪 Z7-W": [
    "Mokai Z7-W",
    "모카이 Z7-W"
  ],
  "魔怪 Z7圣诞气球": [
    "Monster Z7 Christmas Balloon",
    "몬스터Z7 크리스마스 풍선"
  ],
  "魔怪 Z7圣诞版": [
    "Mokai Z7 Christmas Edition",
    "모카이 Z7 크리스마스 에디션"
  ],
  "魔怪 Z7尾翼部件": [
    "Mokai Z7 rear wing parts",
    "모카이 Z7 리어윙 파츠"
  ],
  "魔怪PRO": [
    "MONSTER PRO",
    "몬스터 PRO"
  ],
  "魔怪PRO-W部件": [
    "Monster PRO-W Parts",
    "몬스터 PRO-W 부품"
  ],
  "魔怪PRO-XE": [
    "Monster PRO-XE",
    "몬스터 PRO-XE"
  ],
  "魔怪SR": [
    "Monster SR",
    "몬스터 SR"
  ],
  "魔怪SR W部件": [
    "Monster SR W Parts",
    "몬스터 SR W 부품"
  ],
  "魔怪SR-W": [
    "Monster SR-W",
    "몬스터 SR-W"
  ],
  "魔怪Z7无限券": [
    "Mokai Z7 Unlimited Coupon",
    "모카이 Z7 무제한 쿠폰"
  ],
  "魔怪徽章头饰": [
    "Monster Badge Headband",
    "몬스터배지 머리띠"
  ],
  "魔怪徽章气球": [
    "Monster Badge Balloon",
    "몬스터뱃지 풍선"
  ],
  "魔术师宝宝": [
    "Bazzi the Magician",
    "마법사배찌"
  ],
  "魔棒手杖": [
    "Magic Wand Cane",
    "마법봉 지팡이"
  ],
  "魔法之匙": [
    "Magic Key",
    "마법의 열쇠"
  ],
  "魔法之尘": [
    "Magic Dust",
    "마법의 가루"
  ],
  "魔法勺": [
    "Magic Spoon",
    "마법의 숟가락"
  ],
  "魔法印章": [
    "Magic Seal",
    "마법의 봉인"
  ],
  "魔法头饰": [
    "Magic Headband",
    "Magic 머리띠"
  ],
  "魔法师宝宝": [
    "Magician Bazzi",
    "마법사배찌"
  ],
  "魔法师手杖": [
    "Magician Cane",
    "마법사 지팡이"
  ],
  "魔法帽": [
    "Magic Hat",
    "마법의 모자"
  ],
  "魔法手杖": [
    "Magic Cane",
    "매직 지팡이"
  ],
  "魔法手杖气球": [
    "Magic Cane Balloon",
    "매직 지팡이 풍선"
  ],
  "魔法手杖箱": [
    "Magic Cane Box",
    "마법의 사냥 상자"
  ],
  "魔法放大护目镜": [
    "Magic Magnifying Goggles",
    "마법 증폭 고글"
  ],
  "魔法雪球": [
    "Magic Snowball",
    "마법의 눈덩이"
  ],
  "魔法饼干": [
    "Magic Cookie",
    "마법 쿠키"
  ],
  "魔界四不像 迅": [
    "Demon Realm Sibuxiang XUN",
    "마계 사불상 XUN"
  ],
  "魔界车手栏背景": [
    "Demon Rider Slot Background",
    "악마 영역의 움직임 배경"
  ],
  "魔鬼鲨鱼 9": [
    "Devil Shark 9",
    "악마상어 9"
  ],
  "鱼漂气球": [
    "Fish Balloon",
    "물고기 뜨 풍선"
  ],
  "鱼缸气球": [
    "Fish Tank Balloon",
    "어항 풍선"
  ],
  "鱼钩护目镜": [
    "Fishhook Goggles",
    "Fishhook 고글"
  ],
  "鱼鱼猫食": [
    "Fish Cat Food",
    "생선 고양이 먹이"
  ],
  "鱿鱼头饰": [
    "Squid Headband",
    "오징어 머리띠"
  ],
  "鱿鱼船长": [
    "Captain Squid",
    "캡틴오징어"
  ],
  "鲁希德高级防尘眼镜 浅绿色": [
    "Ruhid Premium Dustproof Glasses Light Green",
    "루히드 프리미엄 방진 안경 라이트 그린"
  ],
  "鲜美烤鱼头饰": [
    "Delicious Grilled Fish Headband",
    "맛있는 생선구이 머리띠"
  ],
  "鲜肉月饼气球": [
    "Fresh Meat Mooncake Balloon",
    "신선한 고기 월병 풍선"
  ],
  "鲤鱼": [
    "Carp",
    "잉어"
  ],
  "鲤鱼气球": [
    "Carp Balloon",
    "잉어 풍선"
  ],
  "鲨鱼 V1": [
    "Shark V1",
    "샤크 V1"
  ],
  "鲨鱼宝宝": [
    "Shark Bazzi",
    "상어배찌"
  ],
  "鲨鱼气球": [
    "Shark Balloon",
    "상어 풍선"
  ],
  "鲨鱼船长 9": [
    "Captain Shark 9",
    "캡틴 샤크 9"
  ],
  "鲲鹏": [
    "Kunpeng",
    "곤붕"
  ],
  "鲲鹏之势": [
    "Kunpeng’s momentum",
    "곤붕의 기세"
  ],
  "鲲鹏之势 迅": [
    "Kunpeng’s momentum XUN",
    "곤붕 기세는 빠르다 XUN"
  ],
  "鲲鹏之势头饰": [
    "Kunpeng's Might Headband",
    "곤붕의 기세 머리띠"
  ],
  "鲲鹏之势气球": [
    "Kunpeng’s momentum Balloon",
    "곤붕지시 풍선"
  ],
  "鸟护目镜": [
    "Bird Goggles",
    "새 고글"
  ],
  "鸡腿头饰": [
    "Chicken Legs Headband",
    "닭다리 머리띠"
  ],
  "鸡腿手杖": [
    "Chicken Leg Cane",
    "닭다리 지팡이"
  ],
  "鸳鸯头饰": [
    "Mandarin Duck Headband",
    "원앙 머리띠"
  ],
  "鸳鸯气球": [
    "Mandarin Duck Balloon",
    "원앙 풍선"
  ],
  "鸿运祥云护目镜": [
    "Lucky Cloud Goggles",
    "행운의구름 고글"
  ],
  "鸿运金猪升级包": [
    "Lucky Golden Pig Upgrade Pack",
    "행운의 황금돼지 업그레이드 팩"
  ],
  "鹊桥飞光 迅": [
    "Magpie Bridge Flying Light XUN",
    "까치다리 플라잉 라이트 XUN"
  ],
  "鹊羽星梭 迅": [
    "Magpie Feather Star Shuttle XUN",
    "까치깃털별셔틀 XUN"
  ],
  "鹊脚印迹": [
    "Magnetic Skid Mark",
    "까치의 발 스키드 마크"
  ],
  "鹦鹉": [
    "Parrot",
    "앵무새"
  ],
  "鹦鹉手杖": [
    "Parrot Cane",
    "앵무새 지팡이"
  ],
  "鹦鹉螺 X": [
    "Nautilus X",
    "노틸러스 X"
  ],
  "鹰头侦探杖": [
    "Eagle Head Detective Staff",
    "이글 헤드 탐정 직원"
  ],
  "鹰面护目镜": [
    "Eagle Goggles",
    "독수리얼굴 고글"
  ],
  "麒麟犄角头饰": [
    "Qilin Horn Headband",
    "기린 뿔 머리띠"
  ],
  "麒麟祝福护目镜": [
    "Qilin wishes Goggles",
    "기린Blessings 고글"
  ],
  "麒麟祝福炫光": [
    "Qilin wishes Aura",
    "기린Blessings 오라"
  ],
  "麦克风头饰": [
    "Microphone Headband",
    "마이크 머리띠"
  ],
  "麦克风手杖": [
    "Microphone Cane",
    "마이크 지팡이"
  ],
  "麦迪娅": [
    "Medea",
    "메디아"
  ],
  "麦迪娅宝石": [
    "Medea Gem",
    "미디어 원석"
  ],
  "麦迪娅小屋宝石": [
    "Medea Cottage Gem",
    "미디어 코티지 젬"
  ],
  "麦迪娅炫光": [
    "Medea Aura",
    "미디어 오라"
  ],
  "麻吉": [
    "Maji",
    "마지"
  ],
  "麻吉头饰": [
    "Maji Headband",
    "마지 머리띠"
  ],
  "麻吉气球": [
    "Maji Balloon",
    "마지 풍선"
  ],
  "麻花（三国版）": [
    "Mahua (Three Kingdoms Edition)",
    "마화(삼국지편)"
  ],
  "麻花（秦汉版）": [
    "Twist (Qin and Han version)",
    "트위스트(진한 버전)"
  ],
  "黄山宝石": [
    "Huangshan Gemstone",
    "황산 원석"
  ],
  "黄手套宝石": [
    "Yellow Glove Gem",
    "노랑장갑 제나"
  ],
  "黄星手套气球": [
    "Yellow Star Gloves Balloon",
    "노란별장갑 풍선"
  ],
  "黄瓜头饰": [
    "Cucumber Headband",
    "오이 머리띠"
  ],
  "黄石": [
    "Yellowstone",
    "옐로우스톤"
  ],
  "黄色2礼盒": [
    "Yellow 2 Gift Box",
    "노란색 2개 선물 상자"
  ],
  "黄色传感器": [
    "Yellow Sensor",
    "노란색 센서"
  ],
  "黄色加速器": [
    "Yellow Accelerator",
    "노란색 액셀러레이터"
  ],
  "黄色加速部件": [
    "Yellow Acceleration Parts",
    "노란색 가속 부품"
  ],
  "黄色十字方向盘": [
    "Yellow cross steering wheel",
    "노란색 십자 핸들"
  ],
  "黄色升级箱": [
    "Yellow Upgrade Box",
    "노란색 업그레이드 상자"
  ],
  "黄色变速箱": [
    "Yellow gearbox",
    "노란색 기어박스"
  ],
  "黄色喇叭": [
    "Yellow horn",
    "노란 뿔"
  ],
  "黄色喷漆": [
    "Yellow Paint",
    "노란색 페인트"
  ],
  "黄色安全轮胎": [
    "Yellow safety tires",
    "노란색 안전 타이어"
  ],
  "黄色宝宝": [
    "Yellow Bazzi",
    "노란배찌"
  ],
  "黄色尾灯": [
    "Yellow tail light",
    "노란색 후미등"
  ],
  "黄色幸运小锅": [
    "Yellow lucky pot",
    "노란 행운의 항아리"
  ],
  "黄色幸运手套": [
    "Yellow Lucky Gloves",
    "노란색 행운의 장갑"
  ],
  "黄色手套2气球": [
    "Yellow Gloves 2 Balloon",
    "노란장갑 2 풍선"
  ],
  "黄色手套宝石": [
    "Yellow Glove Gem",
    "노란 장갑 보석"
  ],
  "黄色手套手杖": [
    "Yellow Gloves Cane",
    "노란장갑 지팡이"
  ],
  "黄色手套气球": [
    "Yellow Glove Balloon",
    "노란장갑 풍선"
  ],
  "黄色手套礼盒": [
    "Yellow Glove Gift Box",
    "노란장갑 선물상자"
  ],
  "黄色星星": [
    "Yellow Star",
    "노란별"
  ],
  "黄色星星锤": [
    "Yellow Star Hammer",
    "노란별해머"
  ],
  "黄色条纹护目镜": [
    "Yellow Striped Goggles",
    "노란 줄무늬 고글"
  ],
  "黄色染色剂": [
    "Yellow Dye",
    "노란색 염색약"
  ],
  "黄色水气球": [
    "Yellow Water Balloon",
    "노란 물 풍선"
  ],
  "黄色水气球(VIP专用)": [
    "Yellow Water Balloon (VIP only)",
    "노란 물 풍선(VIP 전용)"
  ],
  "黄色油泵": [
    "Yellow Oil Pump",
    "노란색 오일 펌프"
  ],
  "黄色烟花炫光": [
    "Yellow Fireworks Aura",
    "노란 불꽃 오라"
  ],
  "黄色爱心气球": [
    "Yellow Heart Balloon",
    "노란 하트 풍선"
  ],
  "黄色礼品盒": [
    "Yellow gift box",
    "노란색 선물 상자"
  ],
  "黄色礼盒": [
    "Yellow gift box",
    "노란색 선물 상자"
  ],
  "黄色福袋": [
    "Yellow Lucky Bag",
    "노란 복주머니"
  ],
  "黄色积木玩具车宠物": [
    "Yellow building blocks toy car pet",
    "노란색 빌딩 블록 장난감 자동차 애완동물"
  ],
  "黄色聚能环": [
    "Yellow Energy Gathering Ring",
    "노란 에너지 수집 반지"
  ],
  "黄色花种": [
    "Yellow flower seeds",
    "노란 꽃 씨앗"
  ],
  "黄色蜡笔气球": [
    "Yellow Crayon Balloon",
    "노란색 크레용 풍선"
  ],
  "黄色蝴蝶结欢迎箱": [
    "Yellow Bow Welcome Box",
    "노란색 나비 환영 상자"
  ],
  "黄色超级喇叭": [
    "Yellow Super Speaker",
    "노란색 슈퍼 스피커"
  ],
  "黄色越野轮胎": [
    "Yellow Off-Road Tires",
    "노란색 오프로드 타이어"
  ],
  "黄色雄鹰": [
    "Yellow Eagle",
    "노란 독수리"
  ],
  "黄色雨靴气球": [
    "Yellow rain boots Balloon",
    "노란 장화 풍선"
  ],
  "黄色魔法饼干": [
    "Yellow Magic Cookies",
    "노란색 마법 쿠키"
  ],
  "黄色龙珠": [
    "Yellow Dragon Ball",
    "노란 드래곤볼"
  ],
  "黄金万能钥匙": [
    "Gold Master Key",
    "골드 마스터 키"
  ],
  "黄金之拳头饰": [
    "Golden Fist Headband",
    "황금주먹 머리띠"
  ],
  "黄金像素宝石": [
    "Gold Pixel Gem",
    "골드 픽셀 보석"
  ],
  "黄金像素礼盒": [
    "Gold Pixel Gift Box",
    "골드 픽셀 선물 상자"
  ],
  "黄金元宝": [
    "Gold Ingot",
    "금괴"
  ],
  "黄金兔SR": [
    "Golden Rabbit SR",
    "황금토끼 SR"
  ],
  "黄金兔宠物": [
    "Golden Rabbit Pet",
    "황금토끼 애완동물"
  ],
  "黄金创世 9": [
    "Golden Creation 9",
    "황금 창조 9"
  ],
  "黄金剑": [
    "Golden Sword",
    "황금검"
  ],
  "黄金剑头饰": [
    "Golden Sword Headband",
    "황금검 머리띠"
  ],
  "黄金印迹": [
    "Gold Skid Mark",
    "골드 크롬 마크"
  ],
  "黄金吉米": [
    "Gold Mobi",
    "골드모비"
  ],
  "黄金图腾气球": [
    "Golden Totem Balloon",
    "황금 토템 풍선"
  ],
  "黄金天马头饰": [
    "Golden Pegasus Headband",
    "황금 천마 머리띠"
  ],
  "黄金天马手杖": [
    "Golden Pegasus Cane",
    "황금 천마 지팡이"
  ],
  "黄金天马护目镜": [
    "Golden Pegasus Goggles",
    "골든 페가수스 고글"
  ],
  "黄金天马流星 V1": [
    "Golden Pegasus Meteor V1",
    "골든 페가수스 메테오 V1"
  ],
  "黄金天马羽翼": [
    "Golden Pegasus Wings",
    "황금 페가수스 날개"
  ],
  "黄金太阳镜": [
    "Gold Sunglasses",
    "골드 선글라스"
  ],
  "黄金威龙 迅": [
    "Golden Dragon XUN",
    "황금룡 XUN"
  ],
  "黄金安全轮胎": [
    "Gold Safety Tires",
    "골드 안전 타이어"
  ],
  "黄金尖锋 9": [
    "Gold Saber 9",
    "골드세이버 9"
  ],
  "黄金尖锋 HT LE": [
    "Gold Saber HT LE",
    "골드세이버 HT LE"
  ],
  "黄金尖锋 HT+ LE": [
    "Gold Saber HT+ LE",
    "골드세이버 HT+ LE"
  ],
  "黄金尖锋HT LE引擎": [
    "Gold Saber HT LE Engine",
    "골드세이버HT LE 엔진"
  ],
  "黄金尖锋HT LE车架": [
    "Gold Saber HT LE Frame",
    "골드세이버HT LE 프레임"
  ],
  "黄金尖锋HT LE车灯": [
    "Gold Saber HT LE Headlight",
    "골드 세이버HT LE 헤드라이트"
  ],
  "黄金尖锋HT LE轮胎": [
    "Gold Saber HT LE Tires",
    "골드세이버HT LE 타이어"
  ],
  "黄金指南针气球": [
    "Golden Compass Balloon",
    "황금 나침반 풍선"
  ],
  "黄金捍卫者SR": [
    "Golden Defender SR",
    "골든 디펜더 SR"
  ],
  "黄金文明主题气球": [
    "Golden Civilization Theme Balloon",
    "황금 파티 테마 풍선"
  ],
  "黄金文明奖牌": [
    "Golden Civilization Medal",
    "황금 파티 메달"
  ],
  "黄金文明宝箱": [
    "Golden Civilization Treasure Chest",
    "황금 파티보물상자"
  ],
  "黄金文明车牌": [
    "Golden Civilization License Plate",
    "황금 파티 번호판"
  ],
  "黄金月兔 X": [
    "Golden Moon Rabbit X",
    "황금달토끼X"
  ],
  "黄金月饼": [
    "Golden Mooncake",
    "황금 월병"
  ],
  "黄金棉花糖 HT LE": [
    "Gold Cotton HT LE",
    "골드코튼 HT LE"
  ],
  "黄金棉花糖 V1": [
    "Gold Cotton V1",
    "골드코튼 V1"
  ],
  "黄金棉花糖 X": [
    "Gold Cotton X",
    "골드 코튼 X"
  ],
  "黄金棉花糖 迅": [
    "Gold Cotton XUN",
    "골드코튼 XUN"
  ],
  "黄金棉花糖零件碎片": [
    "Gold Cotton Part Fragment",
    "골드 코튼파트 조각"
  ],
  "黄金武术熊猫": [
    "Golden Martial Arts Panda",
    "황금 무술 팬더"
  ],
  "黄金油漆滚筒 V1": [
    "Gold Paint Roller V1",
    "골드 페인트 롤러 V1"
  ],
  "黄金油漆滚筒 X": [
    "Gold Paint Roller X",
    "골드 페인트 롤러 X"
  ],
  "黄金海盗船 Z7": [
    "Gold Pirate Ship Z7",
    "황금선 Z7"
  ],
  "黄金海盗船长": [
    "Gold Captain Lodumani",
    "골드 로두마니 선장"
  ],
  "黄金游侠 9": [
    "Golden Ranger 9",
    "골든 레인저 9"
  ],
  "黄金游侠 SR-R": [
    "Gold Ranger SR-R",
    "골드 레인저 SR-R"
  ],
  "黄金游侠 V1": [
    "Golden Ranger V1",
    "골든 레인저 V1"
  ],
  "黄金游侠 X": [
    "Golden Ranger X",
    "골든 레인저 X"
  ],
  "黄金熊猫 9": [
    "Golden Panda 9",
    "황금판다 9"
  ],
  "黄金版皇冠敞篷跑车": [
    "Gold Edition Crown Roadster",
    "골드 에디션 크라운 로드스터"
  ],
  "黄金猎影敞篷跑车": [
    "Gold Shadowhunter Roadster",
    "골드 섀도우헌터 로드스터"
  ],
  "黄金猎犬 HT+": [
    "Golden Retriever HT+",
    "골든 리트리버 HT+"
  ],
  "黄金猪 X": [
    "Golden Pig X",
    "황금돼지X"
  ],
  "黄金猪 X 더미": [
    "Golden Pig X Dummy",
    "황금 돼지 X 더미"
  ],
  "黄金猪宝宝": [
    "Golden Piglet",
    "황금 아기 돼지"
  ],
  "黄金猪宝石": [
    "Golden Pig Gem",
    "황금돼지보석"
  ],
  "黄金猪宠物": [
    "Golden Pig Pet",
    "황금돼지 애완동물"
  ],
  "黄金猪箱": [
    "Golden Pig Box",
    "황금돼지 상자"
  ],
  "黄金猪面具气球": [
    "Golden Pig Mask Balloon",
    "황금돼지 가면 풍선"
  ],
  "黄金甲护目镜": [
    "Golden Armor Goggles",
    "황금갑옷 고글"
  ],
  "黄金礼物盒": [
    "Gold Gift Box",
    "금 선물 상자"
  ],
  "黄金神奇印章": [
    "Gold Magic Seal",
    "금빛 마법의 인장"
  ],
  "黄金神殿之匙": [
    "Key to the Golden Temple",
    "황금사로 가는 열쇠"
  ],
  "黄金神秘部件": [
    "Gold Mystery Component",
    "골드 미스터리 구성 요소"
  ],
  "黄金神金币": [
    "Golden God Lucci",
    "황금신루찌"
  ],
  "黄金神钟": [
    "Golden Divine Bell",
    "황금신종"
  ],
  "黄金神龙 HT-R": [
    "Golden Dragon HT-R",
    "골든 드래곤 HT-R"
  ],
  "黄金神龙 HT＋": [
    "Golden Dragon HT+",
    "골든 드래곤 HT+"
  ],
  "黄金稻穗手杖": [
    "Golden Rice Cane",
    "황금 벼 이삭 지팡이"
  ],
  "黄金竹片": [
    "Golden Bamboo Slices",
    "황금 대나무 조각"
  ],
  "黄金竹片气球": [
    "Gold Bamboo Balloon",
    "황금대나무칩 풍선"
  ],
  "黄金箱": [
    "Gold Box",
    "골드 박스"
  ],
  "黄金美术笔 X": [
    "Gold Art Pen X",
    "골드아트펜 X"
  ],
  "黄金羽翼炫光": [
    "Golden Wings Aura",
    "황금 날개 오라"
  ],
  "黄金翡翠护目镜": [
    "Gold Jade Goggles",
    "금경옥 고글"
  ],
  "黄金舞狮车 V1": [
    "Golden Lion Dance Car V1",
    "황금사자춤차 V1"
  ],
  "黄金角头饰": [
    "Golden Corner Headband",
    "골든 코너 머리띠"
  ],
  "黄金足球 X": [
    "Golden Football X",
    "골든 풋볼 X"
  ],
  "黄金酷币卡": [
    "Gold K-Coin Card",
    "골드 K 코인카드"
  ],
  "黄金锤": [
    "Golden Hammer",
    "황금 망치"
  ],
  "黄金陆战舰 Z7": [
    "Golden Marine Battleship Z7",
    "황금해병전함 Z7"
  ],
  "黄金陆战舰 Z7部件": [
    "Gold Marine Z7 Parts",
    "골드 마린 Z7 부품"
  ],
  "黄金雪人 9": [
    "Golden Snowman 9",
    "황금 눈사람 9"
  ],
  "黄金雪人 迅": [
    "Golden Snowman XUN",
    "황금 눈사람 XUN"
  ],
  "黄金风翼 9": [
    "Golden Wings 9",
    "황금 날개 9"
  ],
  "黄金风翼 V1": [
    "Golden Wind Wing V1",
    "황금바람날개 V1"
  ],
  "黄金风翼 X": [
    "Golden Wind Wings X",
    "황금 바람 날개 X"
  ],
  "黄金风翼 X卡片": [
    "Golden Wings X Card",
    "황금날개 X 카드"
  ],
  "黄金驯鹿 迅": [
    "Golden Reindeer XUN",
    "황금 순록 XUN"
  ],
  "黄金骑士 9": [
    "Gold Knight 9",
    "골드기사 9"
  ],
  "黄金骑士 9 英雄": [
    "Gold Knight 9 Hero",
    "골드기사 9명의 영웅"
  ],
  "黄金骑士 V1": [
    "Gold Knight V1",
    "골드기사 V1"
  ],
  "黄金骑士 X": [
    "Gold Knight X",
    "골드기사 X"
  ],
  "黄金骑士 X卡片": [
    "Gold Knight X Card",
    "골드기사 X 카드"
  ],
  "黄金骑士 Z7+ GT": [
    "Gold Knight Z7+ GT",
    "골드기사 Z7+ GT"
  ],
  "黄金骷髅 9": [
    "Golden Skeleton 9",
    "황금 해골 9"
  ],
  "黄金魔怪 9": [
    "Golden Monster 9",
    "골든 몬스터 9"
  ],
  "黄金鱼竿": [
    "Gold Fishing Rod",
    "골드낚시대"
  ],
  "黄金鱼饵": [
    "Golden Bait",
    "황금 미끼"
  ],
  "黄金鲨 9": [
    "Golden Shark 9",
    "황금상어 9"
  ],
  "黄金鲨 HT": [
    "Golden Shark HT",
    "황금상어 HT"
  ],
  "黄金黑鸟医生": [
    "Golden Blackbird Doctor",
    "황금검은새 박사"
  ],
  "黄金齿轮": [
    "Golden Gear",
    "골든 기어"
  ],
  "黄金齿轮VIP": [
    "Golden Gear VIP",
    "골든기어 VIP"
  ],
  "黄金齿轮底座": [
    "Gold Gear Base",
    "골드 기어 베이스"
  ],
  "黄金齿轮底座VIP": [
    "Gold Gear Base VIP",
    "골드기어 베이스 VIP"
  ],
  "黄金齿轮碎片": [
    "Golden Gear Fragment",
    "골든 기어 조각"
  ],
  "黄金齿轮胶囊": [
    "Golden Gear Capsule",
    "골든 기어 캡슐"
  ],
  "黄金龙护目镜": [
    "Golden Dragon Goggles",
    "골든 드래곤 고글"
  ],
  "黄金龙气球": [
    "Golden Dragon Balloon",
    "골든 드래곤 풍선"
  ],
  "黄金龙舟 9": [
    "Golden Dragon Boat 9",
    "황금용선 9"
  ],
  "黄金龙车 V1": [
    "Golden Dragon Car V1",
    "골든 드래곤 카 V1"
  ],
  "黄金龙车 迅": [
    "Golden Dragon Cart XUN",
    "황금용 수레 XUN"
  ],
  "黄金龙车PRO": [
    "Golden Dragon Car PRO",
    "골든 드래곤 카 PRO"
  ],
  "黄金龙车SR": [
    "Golden Dragon Car SR",
    "골든 드래곤 카 SR"
  ],
  "黄金龙钟": [
    "Golden Dragon Bell",
    "골든 드래곤 벨"
  ],
  "黄铜齿轮": [
    "Brass Gear",
    "황동 기어"
  ],
  "黄铜齿轮VIP": [
    "Brass Gear VIP",
    "브라스 기어 VIP"
  ],
  "黄铜齿轮底座": [
    "Brass Gear Base",
    "브라스 기어 베이스"
  ],
  "黄铜齿轮底座VIP": [
    "Brass Gear Base VIP",
    "브라스 기어 베이스 VIP"
  ],
  "黑兔 V1": [
    "Black Rabbit V1",
    "검은 토끼 V1"
  ],
  "黑兔盒": [
    "Black Rabbit Box",
    "검은 토끼 상자"
  ],
  "黑妞": [
    "Dizni",
    "디지니"
  ],
  "黑妞SR": [
    "Dizni SR",
    "디지니SR"
  ],
  "黑妞专用车 PRO": [
    "Dizni Special Car PRO",
    "디지니특수목적차량PRO"
  ],
  "黑妞复古装": [
    "Dizni retro outfit",
    "디지니복고풍 의상"
  ],
  "黑妞天使必杀技": [
    "Dizni Angel Nirvana",
    "디지니엔젤의 필살기"
  ],
  "黑妞天鹅装": [
    "Dizni swan outfit",
    "디지니백조의상"
  ],
  "黑妞宠物": [
    "Dizni Pet",
    "디지니 펫"
  ],
  "黑妞新年装": [
    "Dizni New Year Outfit",
    "디지니새해복"
  ],
  "黑妞春日气球": [
    "Dizni Spring Balloon",
    "디지니 봄날 풍선"
  ],
  "黑妞春日装": [
    "Dizni spring wear",
    "디지니봄옷"
  ],
  "黑妞气球": [
    "Dizni Balloon",
    "디지니 풍선"
  ],
  "黑妞爱心气球": [
    "Dizni Heart Balloon",
    "디지니 하트 풍선"
  ],
  "黑妞猫咪装": [
    "Dizni Cat Costume",
    "디지니고양이 의상"
  ],
  "黑妞玉子寿司装": [
    "Dizni Tamago Sushi Pack",
    "디지니 타마고 스시 팩"
  ],
  "黑妞的化妆盒": [
    "Dizni’s Makeup Case",
    "디지니의 메이크업 케이스"
  ],
  "黑妞的幸运宝石": [
    "Dizni’s lucky gem",
    "디지니의 행운의 보석"
  ],
  "黑妞的幸运宝石气球": [
    "Dizni’s Lucky Gem Balloon",
    "디지니의 행운의 보석 풍선"
  ],
  "黑妞织女装": [
    "Dizni woven women's clothing",
    "디지니여성직옷"
  ],
  "黑妞角色自选券": [
    "Dizni Character Voucher",
    "디지니캐릭터 이용권"
  ],
  "黑妞计划 迅": [
    "Dizni Project XUN",
    "디지니 프로젝트 XUN"
  ],
  "黑妞车牌": [
    "Dizni license plate",
    "디지니 번호판"
  ],
  "黑妞鲫鱼饼装": [
    "Dizni crucian carp cake",
    "디지니요리 어묵"
  ],
  "黑手党 HT": [
    "Mafia HT",
    "마피아 HT"
  ],
  "黑手党 X": [
    "Mafia X",
    "마피아 X"
  ],
  "黑手党HT无限券": [
    "Mafia HT Unlimited Coupon",
    "마피아 HT 무제한 쿠폰"
  ],
  "黑手套气球": [
    "Black Glove Balloon",
    "검정 장갑 풍선"
  ],
  "黑星陨 HT": [
    "Black Starfall HT",
    "검은 별똥별 HT"
  ],
  "黑星陨 HT+": [
    "Black Starfall HT+",
    "블랙 스타폴 HT+"
  ],
  "黑暗囚主": [
    "Dark Prisoner",
    "암흑의 죄수"
  ],
  "黑暗组织头饰": [
    "Dark Organization Headband",
    "어두운 조직 머리띠"
  ],
  "黑暗组织手杖": [
    "Dark Organization Cane",
    "어두운 조직 지팡이"
  ],
  "黑暗组织气球": [
    "Dark Organization Balloon",
    "어두운 조직 풍선"
  ],
  "黑暗裁决者 V1": [
    "Dark Judge V1",
    "다크 저지 V1"
  ],
  "黑暗阿努比斯 9": [
    "Dark Anubis 9",
    "다크 아누비스 9"
  ],
  "黑曼巴 HT": [
    "Black Mamba HT",
    "블랙 맘바 HT"
  ],
  "黑条纹卡丁车": [
    "Black Stripe Kart",
    "연습카트 블랙라인"
  ],
  "黑杰克": [
    "Black Jack",
    "블랙잭"
  ],
  "黑杰克假发宝宝": [
    "Black Jack Wig Bazzi",
    "블랙잭가발 배찌"
  ],
  "黑板擦头饰": [
    "Blackboard Eraser Headband",
    "칠판지우개 머리띠"
  ],
  "黑板擦气球": [
    "Blackboard Eraser Balloon",
    "칠판지우개 풍선"
  ],
  "黑桃车牌": [
    "Spade license plate",
    "스페이드 번호판"
  ],
  "黑框眼镜": [
    "Black frame glasses",
    "블랙 프레임 안경"
  ],
  "黑水晶苹果": [
    "Black Crystal Apple",
    "블랙 크리스탈 사과"
  ],
  "黑焰 Z7": [
    "Black Flame Z7",
    "검은 불꽃 Z7"
  ],
  "黑焰Z7无限券": [
    "Black Flame Z7 Unlimited Coupon",
    "Black Flame Z7 무제한 쿠폰"
  ],
  "黑狐 9": [
    "Black Fox 9",
    "블랙폭스 9"
  ],
  "黑狐 9 XE": [
    "Black Fox 9 XE",
    "블랙폭스 9 XE"
  ],
  "黑狐 V1": [
    "Black Fox V1",
    "블랙폭스 V1"
  ],
  "黑狐 X": [
    "Black Fox X",
    "흑여우 X"
  ],
  "黑狐 迅": [
    "Black Fox XUN",
    "검은여우 XUN"
  ],
  "黑猩猩 Z7+": [
    "Chimpanzee Z7+",
    "침팬지 Z7+"
  ],
  "黑猫头饰": [
    "Black Cat Headband",
    "검은 고양이 머리띠"
  ],
  "黑猫护目镜": [
    "Black Cat Goggles",
    "검은고양이 고글"
  ],
  "黑白铃铛猫": [
    "Black-and-White Bell Cat",
    "흑백 방울 고양이"
  ],
  "黑禽 HT": [
    "Black Bird HT",
    "블랙버드HT"
  ],
  "黑红尾灯": [
    "Black red tail light",
    "검은색 빨간색 후미등"
  ],
  "黑胶唱片": [
    "Vinyl record",
    "비닐 레코드"
  ],
  "黑胶唱片气球": [
    "Vinyl Record Balloon",
    "바이닐레코드 풍선"
  ],
  "黑色传感器": [
    "Black sensor",
    "블랙 센서"
  ],
  "黑色兔女郎头饰": [
    "Black Bunny Headband",
    "검정 바니걸 머리띠"
  ],
  "黑色兔女郎茜茜": [
    "Black Bunny Cici",
    "검은 바니걸 시시"
  ],
  "黑色加速器": [
    "Black Accelerator",
    "블랙 액셀러레이터"
  ],
  "黑色加速部件": [
    "Black Acceleration Parts",
    "검은색 가속 부품"
  ],
  "黑色十字方向盘": [
    "Black Cross Steering Wheel",
    "블랙 크로스 핸들"
  ],
  "黑色升级礼盒": [
    "Black upgrade gift box",
    "블랙 업그레이드 선물 상자"
  ],
  "黑色变速箱": [
    "Black gearbox",
    "검은색 기어박스"
  ],
  "黑色喷漆": [
    "Black Paint",
    "블랙 페인트"
  ],
  "黑色安全轮胎": [
    "Black Safety Tires",
    "검은색 안전 타이어"
  ],
  "黑色手套礼盒": [
    "Black Glove Gift Box",
    "검은 장갑 선물 상자"
  ],
  "黑色提灯气球": [
    "Black Lantern Balloon",
    "검은 랜턴 풍선"
  ],
  "黑色星星锤": [
    "Black Star Hammer",
    "검은별해머"
  ],
  "黑色染色剂": [
    "Black Dye",
    "검은 염색약"
  ],
  "黑色棉花糖 V1": [
    "Black Cotton V1",
    "블랙코튼 V1"
  ],
  "黑色棉花糖 V1卡片": [
    "Black Cotton V1 Card",
    "블랙코튼 V1 카드"
  ],
  "黑色棉花糖 X": [
    "Black Cotton X",
    "블랙코튼 X"
  ],
  "黑色水气球": [
    "Black Water Balloon",
    "검은물 풍선"
  ],
  "黑色油泵": [
    "Black Oil Pump",
    "블랙 오일 펌프"
  ],
  "黑色海盗船长": [
    "Black Captain Lodumani",
    "블랙 로두마니 선장"
  ],
  "黑色爱情钥匙": [
    "Black Love Key",
    "검은 사랑의 열쇠"
  ],
  "黑色甲虫 9": [
    "Black Beetle 9",
    "검은 딱정벌레 9"
  ],
  "黑色甲虫 V1": [
    "Black Beetle V1",
    "검은 딱정벌레 V1"
  ],
  "黑色甲虫 X": [
    "Black Beetle X",
    "검은 딱정벌레 X"
  ],
  "黑色神钟": [
    "Black Divine Bell",
    "검은 신의 종"
  ],
  "黑色羽毛": [
    "Black Feather",
    "검은 깃털"
  ],
  "黑色聚能环": [
    "Black Energy Ring",
    "검은 에너지 반지"
  ],
  "黑色背心黑杰克": [
    "Black vest Black Jack",
    "검은색 조끼 블랙잭"
  ],
  "黑色蜘蛛网": [
    "Black Spider Web",
    "검은 거미줄"
  ],
  "黑色越野轮胎": [
    "Black Off-Road Tires",
    "블랙 오프로드 타이어"
  ],
  "黑色迷你雯雯": [
    "Black Mini Wenwen",
    "블랙 미니 원원"
  ],
  "黑色钢琴 HT+": [
    "Black Piano HT+",
    "블랙 피아노 HT+"
  ],
  "黑色钢琴气球": [
    "Black Piano Balloon",
    "블랙피아노 풍선"
  ],
  "黑色随机盒": [
    "Black random box",
    "검은색 랜덤박스"
  ],
  "黑色雯雯梳妆盒": [
    "Black Wenwen Dressing Box",
    "블랙 원원 드레싱 박스"
  ],
  "黑色魔方": [
    "Black Rubik’s Cube",
    "검은색 루빅스 큐브"
  ],
  "黑色魔法饼干": [
    "Black Magic Cookies",
    "흑마법 쿠키"
  ],
  "黑色齿轮": [
    "Black Gear",
    "블랙기어"
  ],
  "黑虎 9": [
    "Black Tiger 9",
    "블랙 타이거 9"
  ],
  "黑虎 V1": [
    "Black Tiger V1",
    "블랙 타이거 V1"
  ],
  "黑虎 V1卡片": [
    "Black Tiger V1 Card",
    "블랙 타이거 V1 카드"
  ],
  "黑虎 V1强化齿轮": [
    "Black Tiger V1 Enhanced Gear",
    "Black Tiger V1 강화 기어"
  ],
  "黑虎 V1订阅券": [
    "Black Tiger V1 Subscription Coupon",
    "Black Tiger V1 구독 쿠폰"
  ],
  "黑虎 V1齿轮": [
    "Black Tiger V1 Gear",
    "블랙 타이거 V1 기어"
  ],
  "黑衣绅士猫": [
    "Black gentleman cat",
    "검은 신사 고양이"
  ],
  "黑衣绅士猫气球": [
    "Black gentleman cat Balloon",
    "검은 신사 고양이 풍선"
  ],
  "黑豹 迅": [
    "Black Panther XUN",
    "블랙 팬서 XUN"
  ],
  "黑金龙炫光": [
    "Black Gold Dragon Aura",
    "블랙 골드 드래곤 오라"
  ],
  "黑钻炫光": [
    "Black Diamond Aura",
    "블랙 다이아몬드 오라"
  ],
  "黑马SR": [
    "Dark Horse SR",
    "다크호스 SR"
  ],
  "黑骑士 9": [
    "Black Knight 9",
    "흑기사 9"
  ],
  "黑骑士 9 GT": [
    "Black Knight 9 GT",
    "블랙기사 9 GT"
  ],
  "黑骑士 HT+": [
    "Black Knight HT+",
    "블랙기사 HT+"
  ],
  "黑骑士 PRO-R": [
    "Black Knight PRO-R",
    "블랙기사 PRO-R"
  ],
  "黑骑士 V1": [
    "Black Knight V1",
    "검은기사 V1"
  ],
  "黑骑士 X": [
    "Black Knight X",
    "흑기사 X"
  ],
  "黑骑士 X 体验版": [
    "Black Knight X Trial",
    "흑기사 X 체험판"
  ],
  "黑骑士 Z7": [
    "Black Knight Z7",
    "검은기사 Z7"
  ],
  "黑骑士 迅": [
    "Black Knight XUN",
    "흑기사 XUN"
  ],
  "黑骑士HT+引擎": [
    "Black Knight HT+ engine",
    "블랙기사HT+엔진"
  ],
  "黑骑士HT+无限券": [
    "Black Knight HT+ unlimited coupons",
    "블랙기사HT+무제한쿠폰"
  ],
  "黑骑士HT+车体": [
    "Black Knight HT+ body",
    "블랙기사HT+바디"
  ],
  "黑骑士HT+车灯": [
    "Black Knight HT+ headlight",
    "블랙기사HT+ 차량용 라이트"
  ],
  "黑骑士HT+轮胎": [
    "Black Knight HT+ tires",
    "블랙기사HT+ 타이어"
  ],
  "黑骑士PRO": [
    "Black Knight PRO",
    "블랙기사PRO"
  ],
  "黑骑士SR": [
    "Black Knight SR",
    "블랙기사SR"
  ],
  "黑鲨 9": [
    "Black Shark 9",
    "블랙샤크 9"
  ],
  "黑鲨 HT": [
    "Black Shark HT",
    "블랙샤크 HT"
  ],
  "黑鲨 V1": [
    "Black Shark V1",
    "블랙샤크 V1"
  ],
  "黑鲨 X": [
    "Black Shark X",
    "블랙샤크X"
  ],
  "黑鲨 迅": [
    "Black Shark XUN",
    "흑상어 XUN"
  ],
  "黑鸟医生": [
    "Dr. Blackbird",
    "박사. 블랙버드"
  ],
  "黑鸟医生手杖": [
    "Blackbird Doctor Cane",
    "검은 새 의사 지팡이"
  ],
  "黑龙 9": [
    "Black Dragon 9",
    "블랙 드래곤 9"
  ],
  "黑龙 Z7": [
    "Black Dragon Z7",
    "블랙 드래곤 Z7"
  ],
  "黑龙Z7无限券": [
    "Black Dragon Z7 unlimited coupons",
    "Black Dragon Z7 무제한 쿠폰"
  ],
  "黑龙头饰": [
    "Black Dragon Headband",
    "Black Dragon 머리띠"
  ],
  "黑龙宝宝": [
    "Black Dragon Hatchling",
    "아기 흑룡"
  ],
  "黑龙气球": [
    "Black Dragon Balloon",
    "흑룡 풍선"
  ],
  "黑龙江888车牌": [
    "Heilongjiang 888 license plate",
    "헤이룽장 888 번호판"
  ],
  "黑龙炫光": [
    "Black Dragon Aura",
    "블랙 드래곤 오라"
  ],
  "黑龙王": [
    "Black Dragon King",
    "흑룡왕"
  ],
  "黑龙翅膀": [
    "Black Dragon Wings",
    "흑룡의 날개"
  ],
  "黑龙蛋": [
    "Black Dragon Egg",
    "흑룡의 알"
  ],
  "黛芙": [
    "Dev",
    "데브"
  ],
  "黯泣 9": [
    "Cry 9",
    "울음 9"
  ],
  "黯泣 9体验版": [
    "An Cry 9 trial version",
    "AnCry 9 평가판"
  ],
  "黯泣 V1": [
    "Cry V1",
    "크라이 V1"
  ],
  "黯泣 X": [
    "Cry X",
    "울음 X"
  ],
  "鼠小弟": [
    "Rat Brother",
    "쥐 형님"
  ],
  "鼠小弟头饰": [
    "Rat Brother Headband",
    "Rat Brother 머리띠"
  ],
  "鼠标手杖": [
    "Mouse Cane",
    "마우스 지팡이"
  ],
  "鼠标气球": [
    "Mouse Balloon",
    "마우스 풍선"
  ],
  "齿轮头饰": [
    "Gear Headband",
    "기어 머리띠"
  ],
  "齿轮护目镜": [
    "Gear Goggles",
    "기어 고글"
  ],
  "齿轮碎片": [
    "Gear Fragment",
    "장비 조각"
  ],
  "齿轮碎片气球": [
    "Gear Fragment Balloon",
    "장비 조각 풍선"
  ],
  "齿轮箱": [
    "Gear Box",
    "기어박스"
  ],
  "龙之圣地传统扇": [
    "Dragon Holy Land Traditional Fan",
    "드래곤 성지 전통부채"
  ],
  "龙之射击靶气球": [
    "Dragon Shooting Target Balloon",
    "드래곤 슈팅타겟 풍선"
  ],
  "龙之战袍": [
    "Dragon Tabard",
    "드래곤 휘장"
  ],
  "龙之球拍头饰": [
    "Dragon Racket Headband",
    "Dragon Racket 머리띠"
  ],
  "龙之箭靶气球": [
    "Dragon Balloon",
    "Dragon Arrow Target 풍선"
  ],
  "龙之蚕丝": [
    "Dragon Silk",
    "드래곤 실크"
  ],
  "龙形贴花": [
    "Dragon Decal",
    "드래곤 데칼"
  ],
  "龙珠头饰": [
    "Dragon Ball Headband",
    "드래곤볼 머리띠"
  ],
  "龙珠手杖": [
    "Dragon Ball Cane",
    "드래곤볼 지팡이"
  ],
  "龙珠气球": [
    "Dragon Ball Balloon",
    "드래곤볼 풍선"
  ],
  "龙的传承小屋背景": [
    "Legacy of the Dragon Room Background",
    "The Legacy of the Dragon마이룸 배경"
  ],
  "龙的传承气球": [
    "Dragon’s Legacy Balloon",
    "용의 유산 풍선"
  ],
  "龙舟 9": [
    "Dragon Boat 9",
    "드래곤 보트 9"
  ],
  "龙舟 X": [
    "Dragon Boat X",
    "드래곤보트X"
  ],
  "龙舟气球": [
    "Dragon Boat Balloon",
    "드래곤 보트 풍선"
  ],
  "龙舟炫光": [
    "Dragon Boat Aura",
    "드래곤 보트 오라"
  ],
  "龙舟车 R4": [
    "Dragon Boat Car R4",
    "드래곤 보트카 R4"
  ],
  "龙舟车 SR-R": [
    "Dragon Boat Car SR-R",
    "드래곤 보트카 SR-R"
  ],
  "龙舟车PRO": [
    "Dragon Boat Car PRO",
    "드래곤 보트 카 PRO"
  ],
  "龙舟车SR": [
    "Dragon Boat Car SR",
    "드래곤 보트카 SR"
  ],
  "龙舟车牌": [
    "Dragon Boat License Plate",
    "드래곤 보트 번호판"
  ],
  "龙舟选手奈琳": [
    "Dragon boat racer Narin",
    "드래곤 보트 레이서나린"
  ],
  "龙舟选手宝宝": [
    "Dragon boat player Bazzi",
    "드래곤 보트 레이서 배찌"
  ],
  "龙舟选手雯雯": [
    "Dragon boat player Wenwen",
    "드래곤 보트 레이서 원원"
  ],
  "龙舟选手黑妞": [
    "Dragon boat player Dizni",
    "드래곤 보트 레이서디지니"
  ],
  "龙虾": [
    "Lobster",
    "랍스터"
  ],
  "龙行华夏 车牌": [
    "Longxing Huaxia license plate",
    "롱싱화샤 자동차 번호판"
  ],
  "龙行华夏主题气球": [
    "Dragon Walking Chinese Theme Balloon",
    "Dragon Walking 중국어 테마 풍선"
  ],
  "龙行华夏角色盒": [
    "Dragon Walking China Character Box",
    "드래곤 워킹 차이나 캐릭터 박스"
  ],
  "龙角头饰": [
    "Dragon Horn Headband",
    "용뿔 머리띠"
  ],
  "龙车 9": [
    "Dragon Car 9",
    "드래곤카 9"
  ],
  "龙车 HT+": [
    "Dragon Car HT+",
    "드래곤카 HT+"
  ],
  "龙车PRO": [
    "Dragon Car PRO",
    "드래곤 카트 PRO"
  ],
  "龙车SR": [
    "Dragon Che SR",
    "드래곤체 SR"
  ],
  "龙门鲤鱼 9": [
    "Longmen Carp 9",
    "용문잉어 9"
  ],
  "龙鱼": [
    "Arowana",
    "아로와나"
  ],
  "龙鱼 V1": [
    "Arowana V1",
    "아로와나 V1"
  ],
  "龙鳞印迹": [
    "Dragon Scale Skid Mark",
    "Dragon Scale스키드 마크"
  ],
  "龟龟 HT": [
    "Turtle HT",
    "거북이HT"
  ],
  "龟龟升级工具箱": [
    "Turtle Upgrade Toolbox",
    "거북이 업그레이드 도구 상자"
  ],
  "龟龟印迹": [
    "Turtle Skid Mark",
    "거북이 노브 마크"
  ],
  "龟龟车": [
    "Turtle Car",
    "거북이 자동차"
  ],
  "龟龟车 E2": [
    "Turtle Car E2",
    "거북이자동차 E2"
  ],
  "龟龟车 PRO": [
    "Turtle Car PRO",
    "거북이 자동차 PRO"
  ],
  "龟龟车 V1": [
    "Turtle Car V1",
    "거북이 자동차 V1"
  ],
  "龟龟车-R": [
    "Turtle Car-R",
    "거북이자동차-R"
  ],
  "루콘": [
    "Lucon",
    "루콘"
  ],
  "신 합성 더미": [
    "New Synthesis Dummy",
    "신 합성 더미"
  ],
  "신 합성 더미 S코인1": [
    "New Synthesis Dummy S-Coin 1",
    "신 합성 더미 S코인1"
  ],
  "신 합성 더미 S코인2": [
    "New Synthesis Dummy S-Coin 2",
    "신 합성 더미 S코인2"
  ],
  "신 합성 더미 S코인3": [
    "New Synthesis Dummy S-Coin 3",
    "신 합성 더미 S코인3"
  ],
  "练习用卡丁车 V1": [
    "Practice Kart V1",
    "연습카트 V1"
  ],
  "练习用卡丁车": [
    "Practice Kart",
    "연습 카트"
  ],
  "练习用卡丁车 X": [
    "Practice Kart X",
    "연습용 카트 X"
  ],
  "旧版练习用卡丁车": [
    "Classic Practice Kart",
    "구형 연습 카트"
  ],
  "旧版黑线练习用卡丁车": [
    "Classic Blackline Practice Kart",
    "구형 블랙라인 연습 카트"
  ]
};

// Titles unique to the TW or restored kart catalogs. Regional editions that
// share a CN name use its existing translations and keep their own suffix.
const regionalLabels: Readonly<Record<string, Names>> = {
  "緞帶肥肥 R4": ["Ribbon Pig R4", "리본 돼지 R4"],
  "黃金肥肥R4": ["Golden Pig R4", "황금돼지 R4"],
  "黃金肥肥PRO": ["Golden Pig PRO", "황금돼지 PRO"],
  "雪橇 Z7": ["Bobsleigh Z7", "봅슬레이 Z7"],
  "TAIWAN Z7+(台北鷹)": ["TAIWAN Z7+ (Taipei Eagles)", "TAIWAN Z7+ (타이베이 이글스)"],
  "TAIWAN Z7+(橘子熊)": ["TAIWAN Z7+ (Gamania Bears)", "TAIWAN Z7+ (감마니아 베어스)"],
  "甜心敞篷車 HT": ["Sweetheart Convertible HT", "스위트하트 오픈카 HT"],
  "史提爾HT": ["Steel HT", "스틸 HT"],
  "勞迪雷諾": ["Lodi Renault", "로디 르노"],
  "暗黑暴龍 9": ["Dark Tyrannosaurus 9", "다크 티라노사우루스 9"],
  "橘子 9": ["Orange 9", "오렌지 9"],
  "聖誕樹 9": ["Christmas Tree 9", "크리스마스 트리 9"],
  "積木舒適 9": ["Block Cotton 9", "블록 코튼 9"],
  "颶風 9": ["Hurricane 9", "허리케인 9"],
  "颱風 9": ["Typhoon 9", "타이푼 9"],
  "雷獸 9": ["Thunder Beast 9", "뇌수 9"],
  "脈衝 X": ["Pulse X", "펄스 X"],
  "紙箱 X": ["Cardboard Box X", "종이상자 X"],
  "雷獸 Z7-R": ["Thunder Beast Z7-R", "뇌수 Z7-R"],
  "魔法飛車 HT-R": ["Magic Kart HT-R", "매직 카트 HT-R"],
  "等離子 PXT-R": ["Plasma PXT-R", "플라즈마 PXT-R"],
  "獵犬 HT-R": ["Hound HT-R", "하운드 HT-R"],
  "舒適 HT+ -R": ["Cotton HT+ -R", "코튼 HT+ -R"],
  "尖峰 HT-R": ["Saber HT-R", "세이버 HT-R"],
  "迅雷 SR-R": ["Thunder SR-R", "썬더 SR-R"],
  "等離子 EXV-R": ["Plasma EXV-R", "플라즈마 EXV-R"],
  "樂蒂碰碰車 V1": ["Lotty Bumper Car V1", "로티 범퍼카 V1"],
  "樂莉碰碰車 V1": ["Lorry Bumper Car V1", "로리 범퍼카 V1"],
  "凜風 V1": ["Frostwind V1", "서릿바람 V1"],
  "牛車 V1": ["Ox Cart V1", "달구지 V1"],
  "NEAL Beast等離子 V1": ["NEAL Beast Plasma V1", "NEAL Beast 플라즈마 V1"],
  "黑色兔兔 V1": ["Black Rabbit V1", "검은 토끼 V1"],
  "粉紅兔兔 V1": ["Pink Rabbit V1", "핑크 래빗 V1"],
  "隱形車 9": ["Invisible Kart 9", "투명 카트 9"],
  "隱形車 V1": ["Invisible Kart V1", "투명 카트 V1"],
  "迷你摩托車 HT-R V1": ["Mini Scooter HT-R V1", "미니 스쿠터 HT-R V1"],
  "藍莓棒棒糖HT-V1": ["Blueberry Lollipop HT-V1", "블루베리 막대사탕 HT-V1"],
  "反轉紙箱 X": ["Reverse Cardboard Box X", "리버스 종이상자 X"],
  "等離子SR-T R": ["Plasma SR-T R", "플라즈마 SR-T R"],
  "等離子 EXT-R": ["Plasma EXT-R", "플라즈마 EXT-R"],
  "暴刃-R": ["Rage Blade-R", "레이징 블레이드-R"],
  "Hello Kitty 滑板車 S-R": ["Hello Kitty Scooter S-R", "헬로키티 스쿠터 S-R"],
  "風刃 Z7-R": ["Wind Blade Z7-R", "윈드 블레이드 Z7-R"],
  "黃金暴刃 Z7-R": ["Golden Rage Blade Z7-R", "골든 레이징 블레이드 Z7-R"],
  "閃電戰 HT-R": ["Blitz HT-R", "블리츠 HT-R"],
  "舒適 HT-R": ["Cotton HT-R", "코튼 HT-R"],
  "夜爵 HT-R": ["Night Baron HT-R", "나이트 바론 HT-R"],
  "毒蠍 HT-R": ["Venom Scorpion HT-R", "독전갈 HT-R"],
  "復古老爺車-R": ["Vintage Classic Car-R", "클래식카-R"],
  "風暴-R": ["Storm-R", "스톰-R"],
  "軍用吉普車-R": ["Army Jeep-R", "군용 지프-R"],
  "練習用卡丁車 PRO-R": ["Practice Kart PRO-R", "연습 카트 PRO-R"],
  "舒適 SR-R Type-E": ["Cotton SR-R Type-E", "코튼 SR-R Type-E"],
  "舒適 SR-R Type-B": ["Cotton SR-R Type-B", "코튼 SR-R Type-B"],
  "舒適 SR-R Type-W": ["Cotton SR-R Type-W", "코튼 SR-R Type-W"],
  "舒適 SR-R Type-S": ["Cotton SR-R Type-S", "코튼 SR-R Type-S"],
  "尖峰 PLZ7-R": ["Saber PLZ7-R", "세이버 PLZ7-R"],
  "骷髏惡霸 HT-R": ["Skull Bully HT-R", "해골 악당 HT-R"],
  "量子火-R": ["Quantum Fire-R", "퀀텀 파이어-R"],
  "哈雷 HT-R": ["Harley HT-R", "할리 HT-R"],
  "哈雷 HT-R white": ["Harley HT-R White", "할리 HT-R 화이트"],
  "風暴 HT-R": ["Storm HT-R", "스톰 HT-R"],
  "龍刃 HT-R": ["Dragon Blade HT-R", "드래곤 블레이드 HT-R"],
  "尖峰 HT-R LE": ["Saber HT-R LE", "세이버 HT-R LE"],
  "遊俠 RED-R": ["Ranger RED-R", "레인저 RED-R"],
  "新。等離子 PXT-R": ["New Plasma PXT-R", "뉴 플라즈마 PXT-R"],
  "終結者 V1": ["Terminator V1", "터미네이터 V1"],
  "六代原型車 特殊-R": ["Proto 6 Special-R", "프로토 6 스페셜-R"],
  "國王的遊俠 9": ["King's Ranger 9", "왕의 레인저 9"],
  "舒適 SRX-9-Brown": ["Cotton SRX-9-Brown", "코튼 SRX-9 브라운"],
  "馬拉松 SRX-9-R": ["Marathon SRX-9-R", "마라톤 SRX-9-R"],
  "爆烈SR-R Type-W": ["Burst SR-R Type-W", "버스트 SR-R Type-W"],
  "迅雷SR SE-R": ["Thunder SR SE-R", "썬더 SR SE-R"],
  "福爾摩沙SR-R": ["Formosa SR-R", "포르모사 SR-R"],
  "合金SR-R": ["Solid SR-R", "솔리드 SR-R"],
  "尖峰 Z7-GT R": ["Saber Z7-GT R", "세이버 Z7-GT R"],
  "純愛天使歐都賣 SR-R": ["Pure Love Angel Bike SR-R", "순애천사 바이크 SR-R"],
  "等離子 FXT-R": ["Plasma FXT-R", "플라즈마 FXT-R"],
  "毛筆 V1": ["Calligraphy Brush V1", "붓 V1"],
  "等離子 PXT-R 資源版": ["Plasma PXT-R Resource Edition", "플라즈마 PXT-R 리소스판"],
  "黃金尖峰 SR-R": ["Golden Saber SR-R", "골든 세이버 SR-R"],
  "陆战舰 Z7 资源版": ["Land Battleship Z7 Resource Edition", "육상전함 Z7 리소스판"],
  "方程式 HT 资源版": ["Formula HT Resource Edition", "포뮬러 HT 리소스판"],
  "小浣熊 HT 资源版": ["Little Raccoon HT Resource Edition", "꼬마 너구리 HT 리소스판"],
  "合金 SR 资源版": ["Solid SR Resource Edition", "솔리드 SR 리소스판"],
  "太极 V1": ["Taegeuk V1", "태극 V1"],
  "太极 V1 传奇版": ["Taegeuk V1 Legend", "태극 V1 레전드"],
};

const regionalSources: Record<string, string> = {};
for (const { itemId, title } of [...taiwanVehicles.map(row => row.definition), ...taiwanVehicleVariants]) {
  if (!title) continue;
  regionalSources[`3:${itemId}`] = title;
  const base = title.replace(/\(台服\)$/, "");
  // Untranslated model codes, e.g. TAIWAN Z7+, are already language-neutral.
  const labels = translations[base] ?? regionalLabels[base] ?? [base, base];
  translations[title] = base === title ? labels : [`${labels[0]} (TW)`, `${labels[1]} (TW)`];
}
export const regionalKartSources: Readonly<Record<string, string>> = regionalSources;
export const itemNameTranslations: Readonly<Record<string, Names>> = translations;

/** Korean-only source labels translated for the Chinese interface. */
export const itemChineseNameOverrides: Readonly<Record<string, string>> = {
  "9周年手杖 한국": "9周年手杖（韩国）",
  "V1 합성 더미 S코인1": "V1 合成测试 S币1",
  "V1 합성 더미 S코인2": "V1 合成测试 S币2",
  "V1 합성 더미 S코인3": "V1 合成测试 S币3",
  "V1 합성 테이블": "V1 合成表",
  "剑龙 9 더미": "剑龙 9 测试版",
  "吵闹 더미": "吵闹 测试版",
  "塔尔斯 더미": "塔尔斯 测试版",
  "张飞 더미": "张飞 测试版",
  "探长 더미": "探长 测试版",
  "日影 더미": "日影 测试版",
  "暴龙 9 더미": "暴龙 9 测试版",
  "月熙 더미": "月熙 测试版",
  "索尼克 더미": "索尼克 测试版",
  "纳克鲁斯 더미": "纳克鲁斯 测试版",
  "超级索尼克 더미": "超级索尼克 测试版",
  "金刚龙 9 더미": "金刚龙 9 测试版",
  "阿凯 더미": "阿凯 测试版",
  "黄金猪 X 더미": "黄金猪 X 测试版",
  "루콘": "路币",
  "신 합성 더미": "新合成测试",
  "신 합성 더미 S코인1": "新合成测试 S币1",
  "신 합성 더미 S코인2": "新合成测试 S币2",
  "신 합성 더미 S코인3": "新合成测试 S币3"
};
