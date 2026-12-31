using System;
using UnityEngine;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>The picture over everything while the city is reached (city-loading.ts): one of two, with what is done now in its corner.</summary>
    sealed class CityLoading : MonoBehaviour
    {
        RawImage picture;
        Text words;
        Texture2D art;

        public static CityLoading Show()
        {
            var root = new GameObject("City loading", typeof(Canvas), typeof(CanvasScaler), typeof(GraphicRaycaster));
            root.GetComponent<Canvas>().renderMode = RenderMode.ScreenSpaceOverlay;
            root.GetComponent<Canvas>().sortingOrder = 100;
            var scaler = root.GetComponent<CanvasScaler>();
            scaler.uiScaleMode = CanvasScaler.ScaleMode.ScaleWithScreenSize;
            (scaler.referenceResolution, scaler.matchWidthOrHeight) = (new Vector2(1600, 900), 1);
            var view = root.AddComponent<CityLoading>();
            UiKit.Stretch("Ground", root.transform).gameObject.AddComponent<Image>().color = Color.black;
            view.picture = UiKit.Stretch("Picture", root.transform).gameObject.AddComponent<RawImage>();
            view.picture.enabled = false;
            var stage = WebUi.Wanted ? view.picture.transform : root.transform;
            view.words = UiKit.Label("", stage, Vector2.right, WebUi.Wanted ? new Vector2(-32, 18) : new Vector2(-60, 34), new Vector2(1300, 40), WebUi.Wanted ? 21 : 27, TextAnchor.LowerRight, WebUi.Hex(0xffe500)).Outlined(Color.black, 1);
            view.Say("正在连接卡丁城…");
            return view;
        }

        public void ShowMap()
        {
            picture.texture = art = CityData.Picture(UnityEngine.Random.value < 0.5f ? CityData.Parts.loading1 : CityData.Parts.loading2);
            var shape = picture.gameObject.AddComponent<AspectRatioFitter>();
            (shape.aspectMode, shape.aspectRatio) = (WebUi.Wanted ? AspectRatioFitter.AspectMode.FitInParent : AspectRatioFitter.AspectMode.EnvelopeParent, (float)art.width / art.height);
            picture.enabled = true;
        }

        public void Say(string text) { if (this) words.text = text; }
        void OnDestroy() => Destroy(art);
    }

    // The way into 卡丁城 and out of it (lobby-open.ts, race-host.ts), from the lobby's quick entry and from the list of rooms.
    public partial class OnlinePages
    {
        /// <summary>`quick`: from the first page, which one comes back to; else from the list of rooms.</summary>
        private protected async void OpenCity(bool quick)
        {
            if (server.Me == null) { Tell("请先登录"); return; }
            if (City.Current || opening || NeedsStarter() || !quick && Room != null) return;
            opening = true;
            CityLoading loading = null;
            string trouble = null;
            try
            {
                if (!MeetLobby()) { Tell("无法连接卡丁城"); return; }
                loading = CityLoading.Show();
                await CityData.Load(server.Address, part => loading.Say($"正在下载卡丁城资源… {part:P0}"));
                loading.ShowMap();
                loading.Say("正在准备联机资源…");
                await RoomModes.Load();
                await server.LoadOwned();
                var worn = server.Worn;
                if (!lobby.Connected)
                {
                    wornThere = Equipment.Json(worn).ToString();
                    await lobby.Open(server.Address, server.Token, server.Me.account.nickname, worn);
                }
                multi = !quick;
                await City.Enter(RaceGame.Current, (Lobby)lobby, worn, server.Me.account.nickname, loading, reason =>
                {
                    if (loading) UnityEngine.Object.Destroy(loading.gameObject);
                    FromCity(quick, reason);
                });
            }
            catch (OperationCanceledException) { }
            catch (ServerException refused) { trouble = refused.Message; }
            catch (LobbyException refused) { trouble = Lobby.Tell(refused); }
            catch (Exception error) { Debug.LogWarning($"city: {error}"); trouble = error.Message; }
            finally
            {
                opening = false;
                if (loading) UnityEngine.Object.Destroy(loading.gameObject);
            }
            if (trouble == null) return;
            FromCity(quick, null);
            Warn("进入卡丁城失败", trouble);
        }

        void FromCity(bool quick, string reason)
        {
            if (quick) lobby.Close();
            multi = !quick && lobby.Connected;
            home();
            if (reason != null) Tell(reason);
        }
    }
}
