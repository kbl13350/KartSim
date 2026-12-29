using System;
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.UI;
using static KartClient.UiKit;

namespace KartClient
{
    partial class OnlinePages
    {
        const float ShopRow = 268;

        void ShowShopGrid(ShopItem[] goods)
        {
            var view = GridView(page, Inner, 166, 0);
            if (goods.Length == 0)
            {
                (grid, showRows) = (null, null);
                Label(search != "" ? "没有找到这个名字" : "这一类没有在售的商品", view, Center,
                    Vector2.zero, new Vector2(700, 60), 32, TextAnchor.MiddleCenter, Soft);
                return;
            }
            var content = GridContent(view, goods.Length, ShopRow, 234, out int columns, out int rows, out float cell);
            var wheel = view.gameObject.AddComponent<ShopWheel>();
            wheel.content = content;
            wheel.viewport = view;
            wheel.horizontal = false;
            wheel.scrollSensitivity = 40;
            wheel.Open(goods, columns, rows, cell, this);
            (grid, showRows) = (wheel, wheel.Refresh);
        }

        /// <summary>ScrollRect tracks the finger and stretches at either edge. After release
        /// a single glide replaces its long inertia tail, including the final alignment.</summary>
        sealed class ShopWheel : UnityEngine.UI.ScrollRect
        {
            const int BufferRows = 3;
            ShopGlide glide;
            OnlinePages owner;
            ShopItem[] goods;
            int columns, rows;
            Row[] pool;
            int first = -1, direction = 1, warmed;
            float scrollWait;
            Texture2D[] pictures;
            int[] cached;

            sealed class Row
            {
                public RectTransform rect;
                public CanvasGroup group;
                public ShopCard[] cards;
                public int index = -1;
            }

            public void Open(ShopItem[] items, int across, int count, float cell, OnlinePages pages)
            {
                owner = pages;
                goods = items;
                columns = across;
                rows = count;
                // The same id can belong to a rider, a kart and several accessories.
                var owned = new HashSet<(int category, int itemId)>();
                foreach (var item in pages.server.Owned)
                    owned.Add((item.category, item.itemId));

                // One row for partial visibility. Keep three more rows of thumbnails
                // on each side so a change of direction normally needs no reads.
                pool = new Row[Math.Min(rows, Mathf.CeilToInt(viewport.rect.height / ShopRow) + 1)];
                pictures = new Texture2D[Math.Min(goods.Length, (pool.Length + 2 * BufferRows) * columns)];
                cached = new int[pictures.Length];
                var top = new Vector2(0.5f, 1);
                for (int r = 0; r < pool.Length; r++)
                {
                    var rect = At("Row", content, top, Vector2.zero, new Vector2(content.sizeDelta.x, ShopRow));
                    var row = pool[r] = new Row { rect = rect, group = rect.gameObject.AddComponent<CanvasGroup>(), cards = new ShopCard[columns] };
                    for (int i = 0; i < columns; i++)
                    {
                        var card = At("Card", rect, TopLeft, new Vector2(i * cell, -6), new Vector2(cell - 14, ShopRow - 14));
                        row.cards[i] = new ShopCard(card, pages, owned);
                    }
                }
                onValueChanged.AddListener(_ => Refresh());
                Refresh();
            }

            public override void OnInitializePotentialDrag(PointerEventData e)
            {
                base.OnInitializePotentialDrag(e);
                if (e.button != PointerEventData.InputButton.Left) return;
                if (glide.Active)
                {
                    // The first press brakes the list without opening the item under it.
                    e.eligibleForClick = false;
                    glide.Stop();
                    scrollWait = 0.08f;
                }
            }

            public override void OnBeginDrag(PointerEventData e)
            {
                if (e.button == PointerEventData.InputButton.Left) StopMovement();
                base.OnBeginDrag(e);
            }

            public override void OnEndDrag(PointerEventData e)
            {
                base.OnEndDrag(e);
                if (e.button == PointerEventData.InputButton.Left && IsActive()) Settle(velocity.y);
            }

            public override void OnScroll(PointerEventData e)
            {
                StopMovement();
                base.OnScroll(e);
                scrollWait = 0.1f;
            }

            public override void StopMovement()
            {
                base.StopMovement();
                glide.Stop();
                scrollWait = 0;
            }

            void Settle(float speed)
            {
                base.StopMovement();
                glide.Start(content.anchoredPosition.y, speed, ShopRow, content.rect.height - viewport.rect.height);
            }

            protected override void LateUpdate()
            {
                if (pool == null) return;
                float dt = Time.unscaledDeltaTime;
                if (scrollWait > 0 && UnityEngine.InputSystem.Pointer.current?.press.isPressed != true)
                {
                    scrollWait -= dt;
                    if (scrollWait <= 0) Settle(0);
                }
                if (glide.Active)
                {
                    // The glide already returns overscroll to the edge. Don't let
                    // ScrollRect's elastic spring also move it in this same frame.
                    var previous = movementType;
                    movementType = MovementType.Unrestricted;
                    SetContentAnchoredPosition(new Vector2(0, glide.Advance(dt)));
                    try { base.LateUpdate(); }
                    finally { movementType = previous; }
                }
                else base.LateUpdate();
                Prefetch();
            }

            public void Refresh()
            {
                float y = content.anchoredPosition.y, height = viewport.rect.height;
                int start = Mathf.Clamp(Mathf.FloorToInt(y / ShopRow), 0, rows - pool.Length);
                if (start != first)
                {
                    direction = start > first ? 1 : -1;
                    first = start;
                    warmed = 0;
                }
                for (int r = start; r < start + pool.Length; r++)
                {
                    var row = pool[r % pool.Length];
                    if (row.index != r)
                    {
                        row.index = r;
                        for (int col = 0; col < columns; col++)
                        {
                            int index = r * columns + col;
                            if (index < goods.Length) row.cards[col].Bind(goods[index], PictureAt(index));
                            else row.cards[col].Hide();
                        }
                    }

                    // Only the clipped part turns away. Keep its inner edge flush
                    // with the next full row, with no change to the row pitch.
                    float top = r * ShopRow - y;
                    float edge = Mathf.Clamp01(Mathf.Max(-top, top + ShopRow - height) / ShopRow);
                    float roll = edge * edge;
                    row.rect.localScale = new Vector3(1 - 0.035f * roll, 1 - 0.23f * roll, 1);
                    row.rect.anchoredPosition = new Vector2(0, -r * ShopRow - (top < 0 ? 0.23f * roll * ShopRow : 0));
                    row.group.alpha = 1 - 0.48f * roll;
                }
            }

            Texture2D PictureAt(int index)
            {
                int slot = index % pictures.Length;
                if (cached[slot] != index + 1)
                {
                    if (pictures[slot]) Destroy(pictures[slot]);
                    var item = goods[index];
                    pictures[slot] = ItemPicture.ShopThumbnail(item.category, item.itemId);
                    cached[slot] = index + 1;
                }
                return pictures[slot];
            }

            void Prefetch()
            {
                // Decode in small batches, always starting on the leading edge.
                int range = BufferRows * columns, budget = 3;
                while (warmed < 2 * range && budget > 0)
                {
                    int side = warmed < range ? direction : -direction;
                    int distance = warmed++ % range;
                    int index = side > 0 ? (first + pool.Length) * columns + distance : first * columns - 1 - distance;
                    if (index < 0 || index >= goods.Length || cached[index % pictures.Length] == index + 1) continue;
                    PictureAt(index);
                    budget--;
                }
            }

            protected override void OnDestroy()
            {
                if (owner != null && ReferenceEquals(owner.grid, this)) (owner.grid, owner.showRows) = (null, null);
                if (pictures != null)
                    foreach (var picture in pictures) if (picture) Destroy(picture);
                base.OnDestroy();
            }
        }

        /// <summary>One reusable button. Its listener always uses the item now on the card.</summary>
        sealed class ShopCard
        {
            readonly RectTransform card, picture;
            readonly Slant strip;
            readonly Text title;
            readonly RawImage image;
            readonly HashSet<(int category, int itemId)> owned;
            readonly Dictionary<string, Text> prices = new();
            Text price, flag;
            ShopItem item;

            public ShopCard(RectTransform card, OnlinePages pages, HashSet<(int category, int itemId)> owned)
            {
                this.card = card;
                this.owned = owned;
                var size = card.sizeDelta;
                Clickable(Body(card, Pale, Pale), () => pages.ShowItem(item, null, pages.ShowShop));
                strip = card.Find("Strip").GetComponent<Slant>();
                var top = new Vector2(0.5f, 1);
                title = Label("", card, top, new Vector2(0, -3), new Vector2(size.x - 14, 40), 24, TextAnchor.MiddleCenter, Color.white).Fitted();
                picture = At("Picture", card, top, new Vector2(0, -50), new Vector2(size.x - 24, size.y - 112));
                image = At("Image", picture, Center, Vector2.zero, Vector2.zero).gameObject.AddComponent<RawImage>();
                image.raycastTarget = false;
            }

            public void Hide() => card.gameObject.SetActive(false);

            public void Bind(ShopItem next, Texture2D texture)
            {
                item = next;
                if (!card.gameObject.activeSelf) card.gameObject.SetActive(true);
                var head = Rank(item);
                if (strip.top != head)
                {
                    strip.top = head;
                    strip.bottom = Color.Lerp(head, new Color(0.17f, 0.24f, 0.55f), 0.45f);
                    strip.SetVerticesDirty();
                }
                title.text = item.name;
                bool wrap = title.preferredWidth / 24 * 19 > title.rectTransform.sizeDelta.x;
                title.rectTransform.anchoredPosition = new Vector2(0, wrap ? 5 : -3);
                title.rectTransform.sizeDelta = new Vector2(card.sizeDelta.x - 14, wrap ? 56 : 40);
                title.lineSpacing = wrap ? 0.75f : 1;

                var size = picture.sizeDelta;
                float scale;
                if (texture)
                    scale = Mathf.Min(1.5f, Mathf.Min(size.x / texture.width, size.y / texture.height));
                else
                {
                    // Shared icons stay out of the wheel's disposable texture cache.
                    texture = LocaleArt.Touch(ItemPicture.KindIcon(item.kind));
                    scale = texture ? Mathf.Min(size.x, size.y) * 0.8f / Mathf.Max(texture.width, texture.height) : 0;
                }
                image.texture = texture;
                image.enabled = texture;
                if (texture) image.rectTransform.sizeDelta = new Vector2(texture.width, texture.height) * scale;

                var offer = item.Shown;
                string currency = !item.isAdditional && owned.Contains((item.category, item.itemId)) ? "" : offer.currency;
                if (!prices.TryGetValue(currency, out var label))
                    prices[currency] = label = ShopPrice(card, currency == "" ? null : currency);
                if (label != price)
                {
                    if (price) price.transform.parent.gameObject.SetActive(false);
                    price = label;
                    price.transform.parent.gameObject.SetActive(true);
                }
                if (currency != "") price.text = $"{offer.price:N0}";
                string mark = ShopMark(item);
                if (mark != null)
                {
                    if (!flag) flag = Flag(card, mark);
                    else flag.text = mark;
                }
                if (flag) flag.transform.parent.gameObject.SetActive(mark != null);
            }
        }
    }
}
