using System;
using System.Collections.Generic;
using System.IO;
using UnityEngine;
using UnityEngine.Rendering;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>
    /// A layer that is told anew in every frame what to show, one thing over the other: pictures, parts of pictures, plain
    /// fields and words, with places from its upper left corner. What stays the same costs nothing.
    /// </summary>
    sealed class Sheet
    {
        sealed class Cell
        {
            public RectTransform rect;
            public RawImage image;
            public Material laid;
            public Slices slices;
            public Text words;
            public Rim rim;
        }

        readonly List<Cell> cells = new();
        readonly Dictionary<(string, int), float> widths = new();
        static Material letters;
        int used;

        public readonly RectTransform Root;
        /// <summary>Added to every place, and what everything's cover is multiplied with.</summary>
        public Vector2 Moved;
        public float Alpha = 1;
        /// <summary>How large a pixel of its places is on the page: some of the original's stages have another size.</summary>
        public float Zoom = 1;
        /// <summary>Some pairs of letters stand closer to each other, as where the web client writes a line at once and not letter by letter.</summary>
        public bool Close;
        /// <summary>What pictures are drawn with that are laid on no other way.</summary>
        internal Material Usual;

        public Sheet(string name, Transform parent, float width = 1600, float height = 900) : this(WebUi.Box(name, parent, 0, 0, width, height)) { }

        /// <summary>A canvas of its own, so that its changes do not draw the rest anew.</summary>
        public Sheet(RectTransform root)
        {
            Root = root;
            root.gameObject.AddComponent<Canvas>();
        }

        /// <summary>The letters, when they are not the game's.</summary>
        internal Font Face;

        public void Begin() { used = 0; Moved = Vector2.zero; Alpha = 1; }

        public void End()
        {
            for (int i = used; i < cells.Count; i++) if (cells[i].rect.gameObject.activeSelf) cells[i].rect.gameObject.SetActive(false);
        }

        public void Clear() { Begin(); End(); }

        enum Kind { Picture, Words, Slices }

        Cell Next(float x, float y, float width, float height, Kind kind)
        {
            bool words = kind == Kind.Words;
            if (used == cells.Count) cells.Add(new Cell { rect = UiKit.At("Cell", Root, UiKit.TopLeft, Vector2.zero, Vector2.zero) });
            var cell = cells[used++];
            if (!cell.rect.gameObject.activeSelf) cell.rect.gameObject.SetActive(true);
            if (words && !cell.words)
            {
                cell.words = UiKit.Label("", cell.rect, UiKit.Center, Vector2.zero, Vector2.zero, 16, TextAnchor.MiddleLeft, Color.white);
                if (Face) cell.words.font = Face;
                (cell.words.rectTransform.anchorMin, cell.words.rectTransform.anchorMax, cell.words.supportRichText) = (Vector2.zero, Vector2.one, false);
                cell.words.fontStyle = FontStyle.Normal;  // the game's font is bold by itself
                cell.words.material = letters ? letters : letters = new Material(KartBase.Art.Load<Shader>("KartLetters"));
                cell.rim = cell.words.gameObject.AddComponent<Rim>();
            }
            if (kind == Kind.Slices && !cell.slices) cell.slices = Slices.On(cell.rect);
            if (kind == Kind.Picture && !cell.image)
            {
                cell.image = UiKit.Stretch("Picture", cell.rect).gameObject.AddComponent<RawImage>();
                cell.image.raycastTarget = false;
            }
            if (cell.words && cell.words.enabled != words) cell.words.enabled = words;
            if (cell.image && cell.image.enabled != (kind == Kind.Picture)) cell.image.enabled = kind == Kind.Picture;
            if (cell.slices && cell.slices.enabled != (kind == Kind.Slices)) cell.slices.enabled = kind == Kind.Slices;
            Vector2 size = new Vector2(width, height) * Zoom, at = new Vector2(x + Moved.x + width / 2, -(y + Moved.y + height / 2)) * Zoom;
            if (cell.rect.pivot != UiKit.Center) cell.rect.pivot = UiKit.Center;
            if (cell.rect.sizeDelta != size) cell.rect.sizeDelta = size;
            if (cell.rect.anchoredPosition != at) cell.rect.anchoredPosition = at;
            return cell;
        }

        /// <summary>A picture, or the part `from` of it in pixels; `tint` as 0xrrggbb; turned (degrees) and grown about its middle; `laid` with a material of its own.</summary>
        public void Draw(Texture picture, float x, float y, float width, float height, Rect? from = null, float alpha = 1, int tint = 0xffffff, float turn = 0, float grow = 1, Material laid = null)
        {
            if (!picture || alpha * Alpha <= 0) return;
            if (turn == 0 && grow == 1 && Mathf.Min(width, height) * Root.lossyScale.x * Zoom < 1.5f)
            {
                var corner = Root.TransformPoint(new Vector2(Root.rect.xMin, Root.rect.yMax));
                foreach (var (left, wide, across) in Pixels(x, width, Moved.x, corner.x))
                    foreach (var (top, high, down) in Pixels(y, height, Moved.y, -corner.y)) Lay(picture, left, top, wide, high, from, alpha * across * down, tint, 0, 1, laid);
            }
            else Lay(picture, x, y, width, height, from, alpha, tint, turn, grow, laid);
        }

        void Lay(Texture picture, float x, float y, float width, float height, Rect? from, float alpha, int tint, float turn, float grow, Material laid)
        {
            var cell = Next(x, y, width, height, Kind.Picture);
            if (cell.image.texture != picture) cell.image.texture = picture;
            if (!laid && picture is Texture2D { mipmapCount: 1 }) laid = Usual;
            if (cell.laid != laid) cell.image.material = cell.laid = laid;
            var uv = from is { } part ? new Rect(part.x / picture.width, 1 - part.yMax / picture.height, part.width / picture.width, part.height / picture.height) : new Rect(0, 0, 1, 1);
            if (cell.image.uvRect != uv) cell.image.uvRect = uv;
            var color = WebUi.Hex(tint, alpha * Alpha);
            if (cell.image.color != color) cell.image.color = color;
            Place(cell, turn, grow);
        }

        public void Draw(string picture, float[] at, Rect? from = null, float alpha = 1, int tint = 0xffffff) => Draw(RaceArt.Picture(picture), at[0], at[1], at[2], at[3], from, alpha, tint);
        public void Draw(string picture, float x, float y, float width, float height, Rect? from = null, float alpha = 1, int tint = 0xffffff) => Draw(RaceArt.Picture(picture), x, y, width, height, from, alpha, tint);

        /// <summary>A line about as thin as a pixel of the screen would be lost between two of them: each pixel it touches gets as much of it as it covers, as in the browser.</summary>
        (float at, float size, float part)[] Pixels(float at, float size, float moved, float corner)
        {
            float large = Root.lossyScale.x * Zoom, from = (at + moved) * large + corner, to = from + size * large;
            int first = Mathf.FloorToInt(from + 0.01f), count = Mathf.CeilToInt(to - 0.01f) - first;
            if (size <= 0 || size * large >= 1.5f || count <= 0) return new[] { (at, size, 1f) };
            var pixels = new (float, float, float)[count];
            for (int i = 0; i < count; i++) pixels[i] = ((first + i - corner) / large - moved, 1 / large, Mathf.Min(1, Mathf.Min(to, first + i + 1.01f) - Mathf.Max(from, first + i - 0.01f)));
            return pixels;
        }

        readonly List<Slice> placed = new();

        /// <summary>Parts of one picture on whole pixels of the screen, so that those which touch share their edge (ui/atlas-slice.ts); what fills none is not drawn.</summary>
        public void Draw(Texture picture, List<Slice> slices, float alpha = 1, int tint = 0xffffff, Rect? within = null)
        {
            if (!picture || alpha * Alpha <= 0) return;
            float large = Root.lossyScale.x * Zoom;
            Vector2 corner = Root.TransformPoint(new Vector2(Root.rect.xMin, Root.rect.yMax));
            // Of two pixels equally near the later one, as in the browser.
            float X(float at) => Mathf.Floor((at + Moved.x) * large + corner.x + 0.501f);
            float Y(float at) => Mathf.Floor((at + Moved.y) * large - corner.y + 0.501f);
            placed.Clear();
            float left = float.MaxValue, top = left, right = float.MinValue, foot = right;
            foreach (var slice in slices)
            {
                var from = slice.from;
                if (from.width <= 0 || from.height <= 0 || slice.to.width <= 0 || slice.to.height <= 0) continue;
                var to = Rect.MinMaxRect(X(slice.to.x), Y(slice.to.y), X(slice.to.xMax), Y(slice.to.yMax));
                bool plain = slice.plain || to.width == from.width && to.height == from.height;
                if (within is { } window)
                {
                    var seen = Rect.MinMaxRect(Mathf.Max(to.x, X(window.x)), Mathf.Max(to.y, Y(window.y)), Mathf.Min(to.xMax, X(window.xMax)), Mathf.Min(to.yMax, Y(window.yMax)));
                    float across = from.width / to.width, down = from.height / to.height;
                    (from, to) = (new Rect(from.x + (seen.x - to.x) * across, from.y + (seen.y - to.y) * down, seen.width * across, seen.height * down), seen);
                }
                if (to.width <= 0 || to.height <= 0) continue;
                (left, top, right, foot) = (Mathf.Min(left, to.x), Mathf.Min(top, to.y), Mathf.Max(right, to.xMax), Mathf.Max(foot, to.yMax));
                placed.Add(new Slice(from, to, plain));
            }
            if (placed.Count == 0) return;
            float Page(float at, float from) => (at - from) / large;
            var cell = Next(Page(left, corner.x) - Moved.x, Page(top, -corner.y) - Moved.y, (right - left) / large, (foot - top) / large, Kind.Slices);
            Vector2 middle = new((left + right) / 2, (top + foot) / 2);
            for (int i = 0; i < placed.Count; i++)
            {
                var to = placed[i].to;
                placed[i] = new Slice(placed[i].from, new Rect((to.x - middle.x) / large * Zoom, (to.y - middle.y) / large * Zoom, to.width / large * Zoom, to.height / large * Zoom), placed[i].plain);
            }
            cell.slices.Set(picture, placed);
            var color = WebUi.Hex(tint, alpha * Alpha);
            if (cell.slices.color != color) cell.slices.color = color;
            Place(cell, 0, 1);
        }

        public void Fill(float x, float y, float width, float height, int color, float alpha = 1) => Draw(Texture2D.whiteTexture, x, y, width, height, null, alpha, color);

        static void Place(Cell cell, float turn, float grow, float narrow = 1)
        {
            var turned = Quaternion.Euler(0, 0, -turn);
            var grown = new Vector3(grow * narrow, grow, 1);
            if (cell.rect.localRotation != turned) cell.rect.localRotation = turned;
            if (cell.rect.localScale != grown) cell.rect.localScale = grown;
        }

        /// <summary>A row of figures out of a picture of equal cells; the width it takes.</summary>
        public float Count(string picture, string text, float x, float y, Vector2 cell, string cells, float step = 0, int perRow = 99, float alpha = 1)
        {
            if (step == 0) step = cell.x;
            foreach (char one in text)
            {
                int at = cells.IndexOf(one);
                if (at >= 0) Draw(picture, x, y, cell.x, cell.y, new Rect(at % perRow * cell.x, at / perRow * cell.y, cell.x, cell.y), alpha);
                x += step;
            }
            return text.Length * step;
        }

        /// <summary>Figures as one of the original's figure fields sets them (font-glyph-layout.ts).</summary>
        public void Count(string picture, WebGlyphs of, string text, float x, float y)
        {
            float step = of.fontWidth + of.spaceOffset, room = of.right - of.left - text.Length * step;
            float Whole(float value) => (int)(value + (value < 0 ? -0.5f : 0.5f));
            x += of.left + (of.rightAlign ? Whole(room) : of.centerAlign ? Whole(room * 0.5f) : 0);
            foreach (char one in text)
            {
                var (across, down) = (0f, 0f);
                foreach (char other in of.fontCharacters)
                {
                    if (other == one) { if (one != ' ') Draw(picture, x, y + of.top, of.fontWidth, of.fontHeight, new Rect(of.fontX + across, of.fontY + down, of.fontWidth, of.fontHeight)); break; }
                    if ((across += of.fontWidth) >= of.rowWidth) (across, down) = (0, down + of.fontHeight);
                    if (other == '|') (across, down) = (0, down + of.fontHeight);
                }
                x += step;
            }
        }

        public const int NoRim = -1;

        /// <summary>
        /// Words on one line, `size` pixels high, with a rim unless `rim` is NoRim; its 0.8 pixels look like a browser's stroke of 3, 0.55 like one of 2. They stand in the middle of the
        /// field's height; `align` -1 left, 0 middle, 1 right; `apart` is added after every letter. Too long ones get smaller, down to 10 pixels.
        /// </summary>
        public void Write(string text, float x, float y, float width, float height, int size, int color, int rim = NoRim, int align = -1, float alpha = 1, float thick = 0.8f, bool shrink = true, float apart = 0, float narrow = 1, bool literal = false)
        {
            if (string.IsNullOrEmpty(text) || alpha * Alpha <= 0) return;
            if (shrink)
            {
                string display = literal ? text : GameLanguage.Translate(text);
                while (size > 10 && Wide(display, size) > width) size--;
            }
            // Letters have whole sizes; what is left is drawn out.
            int wanted = size;
            size = Mathf.Max(1, Mathf.RoundToInt(size * Zoom));
            float rest = wanted * Zoom / size;
            var cell = Next(x + width * (1 - 1 / rest) / 2, y + height * (1 - 1 / rest) / 2, width / rest, height / rest, Kind.Words);
            var words = cell.words;
            words.Literal(literal).text = text;
            if (words.fontSize != size) words.fontSize = size;
            var anchor = align < 0 ? TextAnchor.MiddleLeft : align == 0 ? TextAnchor.MiddleCenter : TextAnchor.MiddleRight;
            if (words.alignment != anchor) words.alignment = anchor;
            var ink = WebUi.Hex(color, alpha * Alpha);
            if (words.color != ink) words.color = ink;
            // Unity sets its line a little lower than a browser does.
            var lifted = new Vector2(0, size * 0.056f);
            if (words.rectTransform.anchoredPosition != lifted) words.rectTransform.anchoredPosition = lifted;
            cell.rim.Set(rim, rim == NoRim ? 0 : thick * Zoom / rest, apart * Zoom / rest, align, Close);
            Place(cell, 0, rest, narrow);
        }

        /// <summary>How far a letter reaches; NaN when only Unity knows.</summary>
        public static float Reach(char letter, int size) => letter is >= ' ' and <= '~' ? RaceArt.Data.advance[letter - ' '] * size : Hangul(letter) ? size * Narrow : letter >= 0x2e80 ? size : float.NaN;

        /// <summary>The web client's font has no Korean letters; the browser takes them from a narrower one.</summary>
        public static bool Hangul(char letter) => letter is >= '\uac00' and <= '\ud7a3';
        public const float Narrow = 0.865f;

        public float Wide(string text, int size)
        {
            float wide = 0;
            for (int i = 0; i < text.Length; i++) wide += Reach(text[i], size) - (Close && i > 0 ? ShopUi.Closer(text[i - 1], text[i]) * size : 0);
            if (!float.IsNaN(wide)) return wide;
            if (widths.TryGetValue((text, size), out float known)) return known;
            if (widths.Count > 2000) widths.Clear();
            var settings = new TextGenerationSettings { font = UiKit.Font, fontSize = size, scaleFactor = 1, lineSpacing = 1, color = Color.white,
                horizontalOverflow = HorizontalWrapMode.Overflow, verticalOverflow = VerticalWrapMode.Overflow, textAnchor = TextAnchor.UpperLeft, generationExtents = new Vector2(10000, 1000) };
            return widths[(text, size)] = generator.GetPreferredWidth(text, settings);
        }

        static readonly TextGenerator generator = new();
    }

    /// <summary>A round rim about letters, like a browser's stroke, and letters set apart.</summary>
    sealed class Rim : BaseMeshEffect
    {
        const int Ways = 12;
        static readonly List<UIVertex> from = new(), to = new(), again = new();
        static readonly List<float> shifts = new();
        Color32 color;
        float thick, apart;
        int align;
        bool close;

        public void Set(int rgb, float thick, float apart, int align, bool close)
        {
            Color32 color = WebUi.Hex(Mathf.Max(0, rgb));
            if (this.thick == thick && this.color.Equals(color) && this.apart == apart && this.align == align && this.close == close) return;
            (this.thick, this.color, this.apart, this.align, this.close) = (thick, color, apart, align, close);
            graphic.SetVerticesDirty();
        }

        /// <summary>Puts every letter where a browser would, and `apart` more. Blanks have no corners of their own in Unity's text.</summary>
        void Space()
        {
            var words = (Text)graphic;
            string text = words.text;
            var set = words.cachedTextGenerator.characters;
            float unit = 1 / words.pixelsPerUnit, more = 0;
            shifts.Clear();
            again.Clear();
            for (int letter = 0; letter < text.Length && letter < set.Count; letter++)
            {
                shifts.Add(more);
                float reach = words.font == UiKit.Font ? Sheet.Reach(text[letter], words.fontSize) : words.font == Startup.Bold ? Startup.Reach(text[letter], words.fontSize) : float.NaN, taken = set[letter].charWidth * unit;
                more += apart + (float.IsNaN(reach) ? 0 : reach - taken);
                if (close && letter + 1 < text.Length) more -= ShopUi.Closer(text[letter], text[letter + 1]) * words.fontSize;
            }
            for (int letter = 0, at = 0; letter < shifts.Count && at < from.Count; letter++)
            {
                if (char.IsWhiteSpace(text[letter])) continue;
                bool korean = Sheet.Hangul(text[letter]), narrow = korean && words.font == UiKit.Font;
                float left = set[letter].cursorPos.x * unit;
                for (int i = 0; i < 6; i++, at++)
                {
                    var corner = from[at];
                    if (narrow) corner.position.x = left + (corner.position.x - left) * Sheet.Narrow;
                    corner.position.x += shifts[letter] - (align + 1) / 2f * more;
                    // Unity finds only the thin letters of Korea in the system: twice beside each other they are as heavy as the browser's.
                    if (korean && !narrow) { corner.position.x += 0.3f; again.Add(corner); corner.position.x -= 0.6f; }
                    from[at] = corner;
                }
            }
            from.AddRange(again);
        }

        public override void ModifyMesh(VertexHelper helper)
        {
            if (helper.currentVertCount == 0) return;
            from.Clear(); to.Clear();
            helper.GetUIVertexStream(from);
            Space();
            // The steps lie on each other.
            float cover = 1 - Mathf.Pow(1 - graphic.color.a, 0.25f);
            for (int way = 0; thick > 0 && way < Ways; way++)
            {
                var step = new Vector3(Mathf.Cos(way * Mathf.PI * 2 / Ways), Mathf.Sin(way * Mathf.PI * 2 / Ways)) * thick;
                foreach (var corner in from)
                {
                    var moved = corner;
                    moved.position += step;
                    moved.color = new Color32(color.r, color.g, color.b, (byte)(cover * 255));
                    moved.uv0.z = 1;
                    to.Add(moved);
                }
            }
            to.AddRange(from);
            helper.Clear();
            helper.AddUIVertexTriangleStream(to);
        }
    }

    /// <summary>One piece of a cover (RaceArt) as it is at a moment.</summary>
    sealed class CoverPiece : MaskableGraphic
    {
        static readonly Material[] kinds = new Material[4];
        static Material wipe;
        Cover cover;
        ArtPiece piece;
        int number, picture = 255, before, after;
        float part;
        byte near;

        public override Texture mainTexture => cover != null && picture < cover.textures.Length ? cover.textures[picture] : s_WhiteTexture;

        public void Set(Cover cover, int number)
        {
            (this.cover, this.number, piece, picture, raycastTarget) = (cover, number, cover.pieces[number], 255, false);
            ref var kind = ref kinds[(piece.add ? 1 : 0) + (piece.deep ? 2 : 0)];
            if (!kind) kind = Like(piece.add ? BlendMode.One : BlendMode.OneMinusSrcAlpha, CompareFunction.LessEqual, piece.deep);
            material = kind;
        }

        static Material Like(BlendMode to, CompareFunction test, bool deep, ColorWriteMask seen = ColorWriteMask.All)
        {
            var kind = new Material(KartBase.Art.Load<Shader>("KartCover"));
            kind.SetFloat("_To", (float)to);
            kind.SetFloat("_Test", (float)test);
            kind.SetFloat("_Deep", deep ? 1 : 0);
            kind.SetFloat("_Seen", (float)seen);
            return kind;
        }

        /// <summary>Takes back what else has left its depth on the screen.</summary>
        public static void Wipe(Transform parent)
        {
            var all = UiKit.Stretch("Wipe", parent).gameObject.AddComponent<Image>();
            (all.color, all.raycastTarget) = (new Color(0, 0, 0, 1), false);
            all.material = wipe ? wipe : wipe = Like(BlendMode.Zero, CompareFunction.Always, true, 0);
        }

        public void Show(int frame, int next, float between, float alpha)
        {
            int at = frame * cover.frameBytes + number * 2;
            int seen = cover.body[at + 1];
            (before, after, part) = (frame, cover.body[next * cover.frameBytes + number * 2 + 1] == seen ? next : frame, between);
            float covering = Mathf.Lerp(cover.body[at], cover.body[after * cover.frameBytes + number * 2], between) / 255f * alpha;
            bool on = seen != 255 && (covering > 0 || piece.deep);
            if (enabled != on) enabled = on;
            if (!on) return;
            if (picture != seen) { picture = seen; SetMaterialDirty(); }
            near = cover.body[frame * cover.frameBytes + cover.pieces.Length * 3 + number];
            color = new Color(1, 1, 1, covering);
            SetVerticesDirty();
        }

        protected override void OnPopulateMesh(VertexHelper helper)
        {
            helper.Clear();
            if (cover?.body == null) return;
            var body = cover.body;
            var tint = new Color32(near, 255, 255, (byte)(color.a * 255));
            int from = before * cover.frameBytes + cover.corners[number], to = after * cover.frameBytes + cover.corners[number];
            int places = before * cover.frameBytes + cover.places[number], later = after * cover.frameBytes + cover.places[number];
            for (int i = 0; i < piece.count; i++, from += 4, to += 4)
            {
                float x = Mathf.Lerp(BitConverter.ToInt16(body, from), BitConverter.ToInt16(body, to), part) / cover.fine, y = Mathf.Lerp(BitConverter.ToInt16(body, from + 2), BitConverter.ToInt16(body, to + 2), part) / cover.fine;
                Vector2 uv = piece.moves
                    ? new(Mathf.Lerp(BitConverter.ToSingle(body, places + i * 8), BitConverter.ToSingle(body, later + i * 8), part), Mathf.Lerp(BitConverter.ToSingle(body, places + i * 8 + 4), BitConverter.ToSingle(body, later + i * 8 + 4), part))
                    : new(piece.uv[i * 2], piece.uv[i * 2 + 1]);
                helper.AddVert(new Vector3(x, -y), tint, new Vector2(uv.x, 1 - uv.y));
            }
            for (int i = 0; i + 2 < piece.index.Length; i += 3) helper.AddTriangle(piece.index[i], piece.index[i + 1], piece.index[i + 2]);
        }
    }

    /// <summary>Shows a cover at a moment of its run.</summary>
    sealed class CoverPlayer
    {
        readonly RectTransform root;
        CoverPiece[] pieces;
        Cover cover;
        Vector2 corner;
        bool wiped;

        public CoverPlayer(string name, Transform parent)
        {
            root = WebUi.Box(name, parent, 0, 0, 1600, 900);
            root.gameObject.AddComponent<Canvas>();
        }

        /// <summary>Covers a field of another shape, or stands whole in its middle.</summary>
        public void Fit(float width, float height, bool whole = false)
        {
            float grown = whole ? Mathf.Min(width / 1600, height / 900) : Mathf.Max(width / 1600, height / 900);
            (root.localScale, corner) = (new Vector3(grown, grown, 1), new Vector2((width - 1600 * grown) / 2, (900 * grown - height) / 2));
        }

        public void Hide() { if (root.gameObject.activeSelf) root.gameObject.SetActive(false); }

        public void Show(string name, double ms, float alpha, Vector2 moved = default) => Show(RaceArt.Cover(name), ms, alpha, moved);

        public void Show(Cover wanted, double ms, float alpha, Vector2 moved = default)
        {
            if (wanted == null || !wanted.Ready || ms < 0 || ms >= wanted.durationMs || alpha <= 0) { Hide(); return; }
            if (!root.gameObject.activeSelf) root.gameObject.SetActive(true);
            root.anchoredPosition = corner + new Vector2(moved.x, -moved.y);
            if (cover != wanted)
            {
                if (pieces != null) foreach (var old in pieces) UnityEngine.Object.Destroy(old.gameObject);
                cover = wanted;
                pieces = new CoverPiece[cover.pieces.Length];
                if (!wiped) CoverPiece.Wipe(root);
                wiped = true;
                for (int i = 0; i < pieces.Length; i++)
                {
                    pieces[i] = UiKit.At("Piece", root, UiKit.TopLeft, Vector2.zero, new Vector2(1600, 900)).gameObject.AddComponent<CoverPiece>();  // a mask asks for the size
                    pieces[i].Set(cover, i);
                }
            }
            float at = (float)(ms / cover.stepMs);
            int frame = Mathf.Min((int)at, cover.frames - 1), next = Mathf.Min(frame + 1, cover.frames - 1);
            int order = frame * cover.frameBytes + pieces.Length * 2;
            for (int i = 0; i < pieces.Length; i++)
            {
                int piece = cover.body[order + i];
                if (piece == 255) break;
                if (pieces[piece].transform.GetSiblingIndex() != i + 1) pieces[piece].transform.SetSiblingIndex(i + 1);
            }
            for (int i = 0; i < pieces.Length; i++) pieces[i].Show(frame, next, at - frame, alpha);
        }
    }
}
