from datetime import datetime, timedelta, timezone
from io import BytesIO
import os

import altair as alt
import pandas as pd
import streamlit as st
from streamlit.errors import StreamlitSecretNotFoundError

from youtube_data import JAKARTA, YouTube, YoutubeError, channel_filter, date_bounds, video_id

st.set_page_config(page_title="YouTube Content Explorer", page_icon="▶️", layout="wide")

VIDEO_METRICS = {"Views": "views", "Likes": "likes", "Komentar": "comments"}
VIDEO_COLUMNS = ["video_id", "title", "channel", "published_at", "thumbnail", "duration", "views", "likes", "comments", "url"]
COMMENT_COLUMNS = ["comment_id", "parent_id", "video_id", "published_at", "author", "text", "likes"]
ACCENT = "#D64835"


def api_key():
    try:
        return (st.secrets.get("YOUTUBE_API_KEY") or os.getenv("YOUTUBE_API_KEY", "")).strip()
    except StreamlitSecretNotFoundError:
        return os.getenv("YOUTUBE_API_KEY", "").strip()


def number(value):
    return "—" if pd.isna(value) else f"{int(value):,}".replace(",", ".")


def localized(values):
    timestamps = pd.to_datetime(values, format="ISO8601", utc=True, errors="coerce")
    return timestamps.dt.tz_convert(JAKARTA).dt.tz_localize(None)


def format_period(period):
    if period is None:
        return "Semua tanggal publikasi"
    return " – ".join(day.strftime("%d/%m/%Y") for day in period) + " WIB"


def demo_result():
    items = [
        ("demo-01", "Kenapa kota mudah banjir setelah hujan?", "2026-09-04T01:00:00Z", 41200, 1600, 180, "PT12M14S"),
        ("demo-02", "Membaca peta risiko banjir", "2026-09-19T07:00:00Z", 28400, 1250, 480, "PT9M21S"),
        ("demo-03", "Dari mana air hujan mengalir?", "2026-10-03T12:00:00Z", 25600, 930, 132, "PT8M12S"),
        ("demo-04", "Perjalanan menyusuri sungai kota", "2026-10-23T09:00:00Z", 19800, 820, 289, "PT15M8S"),
        ("demo-05", "Apa yang bisa dilakukan warga saat banjir?", "2026-11-05T05:00:00Z", 61300, 2450, 197, "PT10M3S"),
    ]
    videos = [
        dict(zip(VIDEO_COLUMNS, (identifier, title, "Ruang Data Kota", date, "", duration, views, likes, comments, "")))
        for identifier, title, date, views, likes, comments, duration in items
    ]
    return {
        "mode": "Channel", "target": "Ruang Data Kota", "demo": True, "videos": videos,
        "channel": {
            "title": "Ruang Data Kota", "description": "Video penjelasan tentang kota, transportasi, dan lingkungan.",
            "subscribers": 24600, "views": 318400, "videos": 12, "id": "", "thumbnail": "",
        },
        "at": None, "period": None, "limited": False,
    }


def demo_comments(identifier, replies):
    examples = [
        ("c1", "", "Dita", "Apakah ada peta resmi yang bisa dipakai untuk cek wilayah kecamatan?", 32),
        ("c2", "", "Rafi", "Bisa bahas pengaruh saluran air yang tersumbat terhadap genangan?", 11),
        ("c3", "", "Ayu", "Bagian studi kasusnya membantu saya memahami alur air.", 18),
        ("c4", "c1", "Ruang Data Kota", "Coba cek portal data terbuka pemerintah daerah Anda.", 9),
    ]
    return [
        dict(zip(COMMENT_COLUMNS, (cid, parent, identifier, f"2026-11-{10 + i}T08:00:00Z", author, message, likes)))
        for i, (cid, parent, author, message, likes) in enumerate(examples) if replies or not parent
    ]


def get_result(client, mode, target, period, limit, search_order):
    bounds = date_bounds(period)
    channel = None
    limited = False
    if mode == "Channel":
        channel = client.channel(**channel_filter(target))
        videos, limited = client.uploads(channel["upload_list"], limit, bounds)
    elif mode == "Video":
        videos = client.videos([video_id(target)])
        if not videos:
            raise YoutubeError("Video tidak ditemukan atau tidak tersedia.")
    else:
        videos, limited = client.search(target, limit, bounds, search_order)
    return {
        "mode": mode, "target": target, "channel": channel, "videos": videos, "limited": limited,
        "period": period, "at": datetime.now(timezone.utc).astimezone(JAKARTA), "demo": False,
    }


def reset_result(result):
    st.session_state["result"] = result
    st.session_state["comment_results"] = {}
    st.session_state["generation"] = st.session_state.get("generation", 0) + 1


def export_files(frame, label, stem):
    def csv_text(value):
        if isinstance(value, str) and (
            value.startswith(("\t", "\r", "\n")) or value.lstrip().startswith(("=", "+", "-", "@"))
        ):
            return "'" + value
        return value

    csv_frame = frame.map(csv_text)
    buffer = BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        frame.to_excel(writer, sheet_name=label[:31], index=False)
        for row in writer.sheets[label[:31]].iter_rows():
            for cell in row:
                if isinstance(cell.value, str):
                    cell.data_type = "s"

    csv_col, excel_col = st.columns(2)
    csv_col.download_button("Unduh CSV", csv_frame.to_csv(index=False).encode("utf-8-sig"), f"{stem}.csv", "text/csv", key=f"{stem}-csv", on_click="ignore")
    excel_col.download_button(
        "Unduh Excel", buffer.getvalue(), f"{stem}.xlsx",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        key=f"{stem}-excel", on_click="ignore",
    )


def render_header(result):
    channel = result["channel"]
    title = channel["title"] if channel else (result["videos"][0]["title"] if result["mode"] == "Video" else result["target"])
    if result["demo"]:
        st.info("Mode demo · Semua angka, judul, dan komentar di contoh ini fiktif.")
    else:
        st.caption(f'{result["mode"]} · {format_period(result["period"])} · Diambil {result["at"]:%d/%m/%Y %H:%M} WIB')
    st.header(title)
    if channel:
        if channel["description"]:
            with st.expander("Tentang channel"):
                st.write(channel["description"])
                if channel["id"]:
                    st.link_button("Buka channel di YouTube", f'https://www.youtube.com/channel/{channel["id"]}')
        cards = st.columns(4)
        for slot, label, value in zip(
            cards,
            ["Subscriber publik", "Total views channel", "Video publik channel", "Video dalam hasil"],
            [channel["subscribers"], channel["views"], channel["videos"], len(result["videos"])],
        ):
            slot.metric(label, number(value), border=True)
        st.caption("Subscriber publik dapat dibulatkan atau disembunyikan. Filter tanggal berlaku untuk daftar video di bawah.")
    elif result["mode"] == "Query":
        st.metric("Video dalam hasil pencarian", number(len(result["videos"])), border=True)


def render_uploads(frame):
    published = localized(frame["published_at"]).dropna()
    if published.empty:
        return
    months = published.dt.to_period("M")
    monthly = months.value_counts().sort_index().rename("uploads").reset_index(name="uploads")
    monthly.columns = ["month", "uploads"]
    monthly["month"] = monthly["month"].astype(str)
    chart = alt.Chart(monthly).mark_bar(color="#32685B", cornerRadiusEnd=3).encode(
        x=alt.X("month:O", title=None, sort="ascending"),
        y=alt.Y("uploads:Q", title="Video", axis=alt.Axis(tickMinStep=1)),
        tooltip=[alt.Tooltip("month:O", title="Bulan publikasi"), alt.Tooltip("uploads:Q", title="Video dalam hasil")],
    ).properties(height=140)
    st.markdown("**Unggahan per bulan dalam hasil**")
    st.altair_chart(chart, width="stretch")


def render_performance(frame, generation, is_demo):
    st.subheader("Performa video")
    st.caption("Statistik kumulatif saat data diambil. Tanggal di grafik menunjukkan waktu publikasi.")
    metric_label = st.radio("Ukur berdasarkan", list(VIDEO_METRICS), horizontal=True, key=f"metric-{generation}")
    metric_field = VIDEO_METRICS[metric_label]
    plotted = frame.assign(published_local=localized(frame["published_at"])).dropna(subset=[metric_field])
    plotted[metric_field] = plotted[metric_field].astype("float64")
    ranking = plotted.nlargest(10, metric_field).copy()
    chart_selection = []
    chart_left, chart_right = st.columns([1.2, 1])
    if ranking.empty:
        st.info(f"Statistik {metric_label.lower()} belum tersedia untuk daftar ini.")
    else:
        ranking["label"] = ranking["title"].str.slice(0, 46) + " · " + ranking["video_id"].str[-4:]
        selection = alt.selection_point(name="pilihan_video", fields=["video_id"], toggle=False)
        bar = alt.Chart(ranking).mark_bar(cornerRadiusEnd=4).encode(
            x=alt.X(f"{metric_field}:Q", title=metric_label),
            y=alt.Y("label:N", sort="-x", title=None, axis=alt.Axis(labelLimit=265)),
            color=alt.condition(selection, alt.value(ACCENT), alt.value("#C8D0CC")),
            tooltip=[alt.Tooltip("title:N", title="Video"), alt.Tooltip(f"{metric_field}:Q", title=metric_label, format=",")],
        ).add_params(selection).properties(height=310)
        chart_left.markdown("**Peringkat 10 video**")
        event = chart_left.altair_chart(bar, width="stretch", on_select="rerun", selection_mode="pilihan_video", key=f"ranking-{generation}-{metric_field}")
        chart_selection = event.selection.get("pilihan_video", [])
    dated = plotted.dropna(subset=["published_local"])
    if not dated.empty:
        dot = alt.Chart(dated).mark_circle(size=95, opacity=0.83, color="#32685B").encode(
            x=alt.X("published_local:T", title="Tanggal publikasi (WIB)"),
            y=alt.Y(f"{metric_field}:Q", title=metric_label),
            tooltip=[
                alt.Tooltip("title:N", title="Video"),
                alt.Tooltip("published_local:T", title="Terbit", format="%d/%m/%Y %H:%M"),
                alt.Tooltip(f"{metric_field}:Q", title=metric_label, format=","),
            ],
        ).properties(height=310)
        chart_right.markdown("**Video menurut waktu unggah**")
        chart_right.altair_chart(dot, width="stretch")

    selected_id = chart_selection[0].get("video_id") if chart_selection else None
    ordered = frame.sort_values(metric_field, ascending=False, na_position="last")
    show = ordered[["thumbnail", "title", "channel", "published_at", "views", "likes", "comments", "url"]].copy()
    show["published_at"] = localized(show["published_at"])
    with st.expander(f'Daftar {len(show)} video dan unduhan'):
        st.dataframe(
            show, hide_index=True, width="stretch",
            column_config={
                "thumbnail": st.column_config.ImageColumn("Thumbnail"),
                "title": "Video", "channel": "Channel", "views": "Views", "likes": "Likes", "comments": "Komentar",
                "published_at": st.column_config.DatetimeColumn("Terbit (WIB)", format="DD/MM/YYYY HH:mm"),
                "url": st.column_config.LinkColumn("YouTube", display_text="Buka"),
            },
            column_order=(["thumbnail"] if not is_demo else []) + ["title", "channel", "published_at", "views", "likes", "comments"] + (["url"] if not is_demo else []),
        )
        export_files(ordered[VIDEO_COLUMNS], "Video", "youtube_video_demo" if is_demo else "youtube_video")
    if selected_id in frame["video_id"].values:
        return selected_id
    return ordered.iloc[0]["video_id"]


def render_video(row):
    st.subheader("Detail & percakapan")
    if row["thumbnail"]:
        thumb_col, title_col = st.columns([1, 3])
        thumb_col.image(row["thumbnail"], width="stretch")
    else:
        title_col = st.container()
    title_col.markdown("**Video terpilih**")
    title_col.write(row["title"])
    title_col.caption(row["channel"])
    published = localized(pd.Series([row["published_at"]])).iloc[0]
    if pd.notna(published):
        title_col.caption(f"Terbit {published:%d/%m/%Y %H:%M} WIB")
    if row["url"]:
        title_col.link_button("Tonton di YouTube", row["url"])
    for slot, (label, field) in zip(st.columns(3), VIDEO_METRICS.items()):
        slot.metric(label, number(row[field]), border=True)


def render_comments(row, result, key, generation):
    identifier = row["video_id"]
    with st.form(f"comment-options-{generation}-{identifier}"):
        left, middle, right = st.columns(3)
        limit = left.selectbox("Batas baris", [100, 300, 1000], index=0)
        mode = middle.selectbox("Prioritas pengambilan", ["Terbaru", "Relevansi"])
        include_replies = right.checkbox("Sertakan balasan", value=False)
        submit = st.form_submit_button("Ambil komentar", type="primary")
    if submit:
        if result["demo"]:
            rows, notice = demo_comments(identifier, include_replies), ""
        else:
            with st.spinner("Mengambil komentar dan balasan…"):
                rows, notice = YouTube(key).comments(
                    identifier, limit, "time" if mode == "Terbaru" else "relevance", include_replies,
                )
        st.session_state["comment_results"][identifier] = (rows, notice, include_replies, mode)
    saved = st.session_state["comment_results"].get(identifier)
    if saved is None:
        st.caption("Pilih cakupan komentar di atas untuk mulai membaca percakapannya.")
        return
    rows, notice, replies, order = saved
    if notice:
        st.warning(notice)
    if not rows:
        if not notice:
            st.info("Belum ada komentar publik yang tersedia.")
        return
    comments = pd.DataFrame(rows, columns=COMMENT_COLUMNS)
    st.caption(f"{len(rows):,} baris terkumpul · Prioritas {order.lower()} · " + ("Komentar utama dan balasan" if replies else "Komentar utama"))
    query_col, sort_col = st.columns([2, 1])
    match = query_col.text_input("Cari kata dalam komentar", key=f"match-{generation}-{identifier}").strip()
    sort_option = sort_col.selectbox("Urutkan hasil", ["Urutan utas", "Terbaru", "Like terbanyak"], key=f"sort-{generation}-{identifier}")
    visible = comments[comments["text"].str.contains(match, case=False, regex=False, na=False)] if match else comments
    if sort_option != "Urutan utas":
        visible = visible.sort_values("published_at" if sort_option == "Terbaru" else "likes", ascending=False, na_position="last")
    if visible.empty:
        st.info("Kata tersebut belum ditemukan pada komentar yang terkumpul.")
    else:
        table = visible[["published_at", "author", "text", "likes", "parent_id"]].copy()
        table["published_at"] = localized(table["published_at"])
        table["parent_id"] = table["parent_id"].map(lambda value: "Balasan" if value else "Komentar utama")
        st.dataframe(
            table, hide_index=True, width="stretch",
            column_config={
                "published_at": st.column_config.DatetimeColumn("Waktu (WIB)", format="DD/MM/YYYY HH:mm"),
                "author": "Penulis", "text": st.column_config.TextColumn("Komentar", width="large"),
                "likes": "Like komentar", "parent_id": "Jenis",
            },
        )
    if replies and sort_option == "Urutan utas":
        matched_ids = set(visible["comment_id"])
        parents = set(visible["parent_id"]) | matched_ids
        threads = comments[(comments["parent_id"] == "") & comments["comment_id"].isin(parents)]
        with st.expander("Baca utas komentar"):
            for thread in threads.head(12).itertuples(index=False):
                with st.container(border=True):
                    st.write(thread.author)
                    st.text(thread.text)
                    for reply in comments[comments["parent_id"] == thread.comment_id].itertuples(index=False):
                        st.caption(f"Balasan dari {reply.author}")
                        st.text(reply.text)
            if len(threads) > 12:
                st.caption("Menampilkan 12 utas pertama. Gunakan pencarian untuk mempersempit hasil.")
    st.caption("Unduhan berisi komentar yang lolos pencarian saat ini.")
    export_files(visible[COMMENT_COLUMNS], "Komentar", f"komentar_{identifier}")


key = api_key()
today = datetime.now(JAKARTA).date()
st.sidebar.header("Eksplorasi YouTube")
mode = st.sidebar.radio("Sumber data", ["Channel", "Video", "Kata kunci"])
use_date = mode != "Video" and st.sidebar.checkbox("Batasi tanggal publikasi")
if not key:
    st.sidebar.info("Demo tersedia. Tambahkan YOUTUBE_API_KEY di Streamlit Secrets untuk mengambil data YouTube.")
with st.sidebar.form("source"):
    labels = {"Channel": "Link channel atau @handle", "Video": "Link atau ID video", "Kata kunci": "Kata kunci YouTube"}
    target = st.text_input(labels[mode])
    period = None
    limit = 1
    order = "relevance"
    if mode != "Video":
        if use_date:
            period = st.date_input("Rentang tanggal (WIB)", (today - timedelta(days=180), today), max_value=today)
        limit = st.selectbox("Batas video", [25, 50, 100, 250] if mode == "Channel" else [10, 25, 50], index=1)
        if mode == "Kata kunci":
            order_label = st.selectbox("Urutan hasil YouTube", ["Relevansi", "Terbaru", "Views"])
            order = {"Relevansi": "relevance", "Terbaru": "date", "Views": "viewCount"}[order_label]
    search = st.form_submit_button("Ambil data", type="primary")
demo = st.sidebar.button("Buka demo", width="stretch")

st.title("YouTube Content Explorer")
st.caption("Telusuri performa channel dan video, lalu baca percakapan penontonnya.")
if "result" not in st.session_state or demo:
    reset_result(demo_result())
if search:
    try:
        if not target.strip():
            raise ValueError("Isi link, ID, atau kata kunci terlebih dahulu.")
        if period is not None and len(period) != 2:
            raise ValueError("Pilih tanggal awal dan akhir.")
        if not key:
            raise ValueError("Tambahkan YOUTUBE_API_KEY di Streamlit Secrets untuk mengambil data YouTube.")
        with st.spinner("Mengambil profil dan statistik video…"):
            reset_result(get_result(YouTube(key), mode, target.strip(), period, limit, order))
    except (ValueError, YoutubeError) as error:
        st.error(str(error))
        st.caption("Dashboard di bawah masih menampilkan hasil sebelumnya.")

result = st.session_state["result"]
generation = st.session_state["generation"]
render_header(result)
frame = pd.DataFrame(result["videos"], columns=VIDEO_COLUMNS)
if result["limited"]:
    st.info("Masih ada video di luar batas pengambilan. Sesuaikan batas atau periode di sidebar jika diperlukan.")
if frame.empty:
    st.info("Tidak ada video yang tersedia untuk pilihan ini.")
else:
    frame[["views", "likes", "comments"]] = frame[["views", "likes", "comments"]].astype("Int64")
    if result["mode"] == "Channel":
        render_uploads(frame)
    if len(frame) > 1:
        suggested = render_performance(frame, generation, result["demo"])
        labels_by_id = frame.set_index("video_id")["title"].to_dict()
        options = frame["video_id"].tolist()
        selected = st.selectbox(
            "Pilih video untuk dibaca komentarnya", options, index=options.index(suggested),
            format_func=labels_by_id.get, key=f"detail-{generation}-{suggested}",
        )
    else:
        selected = frame.iloc[0]["video_id"]
        with st.expander("Unduh data video"):
            export_files(frame[VIDEO_COLUMNS], "Video", "youtube_video_demo" if result["demo"] else "youtube_video")
    row = frame.loc[frame["video_id"] == selected].iloc[0]
    render_video(row)
    render_comments(row, result, key, generation)
