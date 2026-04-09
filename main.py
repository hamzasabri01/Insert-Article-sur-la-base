import pyodbc
import logging
import pandas as pd

# ===========================
# ===========================
logging.basicConfig(
    filename='InsertArticle.log',
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    encoding='utf-8'
)

# ===========================
# ===========================
channel_mapping = {
    "TEST": "esbo..",
    "TEST1": "esbo..",
    "TEST2" : "esbo..",

}

EXCLUDED_MASTERS_EXT = {
    "M1..","M1..","M1.."
}

PRVT_MASTERS = {
    "M1..","M1..","M1.."
}

# ===========================
# ===========================
def connect_to_database(server, db_name):
    conn_str = f'DRIVER={{ODBC Driver 17 for SQL Server}};SERVER={server};DATABASE={db_name};Trusted_Connection=yes;'
    try:
        conn = pyodbc.connect(conn_str)
        msg = f"✅ Successfully connected to database: {db_name}"
        print(msg)
        logging.info(msg)
        return conn
    except pyodbc.Error as e:
        msg = f"❌ Failed to connect to database: {e}"
        print(msg)
        logging.error(msg)
        return None

# ===========================
# ===========================
def handle_article(conn, articles_with_remarque, channel):
    """
    Handle ALL / EXT / DELETE / DELETE PRVT logic using Remarque column
    """

    codes_processed = set()
    cursor = None

    try:
        cursor = conn.cursor()
        logging.info(f"▶ handle_article started | Channel={channel}")

        # ===========================
        # 📌  AffectArtMaster
        # ===========================
        if channel == "SOUK":
            query = """
                SELECT DISTINCT AffectArtMaster
                FROM vendeurs
                WHERE ModeTournée = 2 AND Active = 1
            """
        elif channel == "SMM":
            query = """
                SELECT DISTINCT AffectArtMaster
                FROM vendeurs
                WHERE ModeTournée = 1 AND Active = 1
            """
        else:
            query = """
                SELECT DISTINCT Code
                FROM AffectArtMasters
                WHERE Active = 1
                  AND Code NOT IN ('FOOD_F','MSL_THE','TESTMSL','MSL_WST')
            """

        cursor.execute(query)
        active_codes = [row[0] for row in cursor.fetchall()]

        if not active_codes:
            logging.warning("⚠️ No AffectArtMaster found")
            return []

        # ===========================
        # 📌  Articles 
        # ===========================
        cursor.execute("SELECT Code FROM Articles WHERE Active = 1")
        active_articles = {r[0] for r in cursor.fetchall()}

        is_ext_db = channel in ("CMG", "OS", "ONION")
        delete_all_db = channel in ("AG10", "SMM", "SBD3", "SWS")
        autorise0_db = channel in ("SOUK", "SAP", "TEST")

        # ===========================
        # 🔄 Loop Articles
        # ===========================
        for article, remarque in articles_with_remarque:
            remarque = remarque.upper()

            if article not in active_articles:
                logging.warning(f"⚠️ Article '{article}' inactive or not found")
                continue

            logging.info(f"📌 Article={article} | Remarque={remarque}")

            # ===========================
            # ❌ DELETE PRVT
            # ===========================
            if remarque == "DELETE PRVT" and is_ext_db:
                for code in PRVT_MASTERS:
                    cursor.execute("""
                        DELETE FROM AffectArtDetail
                        WHERE AffectArtMaster = ? AND Article = ?
                    """, (code, article))
                    logging.info(f"🗑 DELETE PRVT | {article} | {code}")
                    codes_processed.add(code)
                continue

            # ===========================
            # ❌ DELETE
            # ===========================
            if remarque == "DELETE":

                if delete_all_db:
                    cursor.execute("""
                        DELETE FROM AffectArtDetail
                        WHERE Article = ?
                    """, article)
                    logging.info(f"🗑 DELETE ALL | {article}")

                elif autorise0_db:
                    cursor.execute("""
                        UPDATE AffectArtDetail
                        SET AutoriseVte = 0
                        WHERE Article = ?
                    """, article)
                    logging.info(f"✏️ AutoriseVte=0 | {article}")

                elif is_ext_db:
                    for code in active_codes:
                        if code in PRVT_MASTERS:
                            cursor.execute("""
                                DELETE FROM AffectArtDetail
                                WHERE AffectArtMaster = ? AND Article = ?
                            """, (code, article))
                            logging.info(f"🗑 DELETE | {article} | {code}")
                        else:
                            cursor.execute("""
                                UPDATE AffectArtDetail
                                SET AutoriseVte = 0
                                WHERE AffectArtMaster = ? AND Article = ?
                            """, (code, article))
                            logging.info(f"✏️ AutoriseVte=0 | {article} | {code}")
                        codes_processed.add(code)
                continue

            # ===========================
            # ✅ ALL / EXT
            # ===========================
            if is_ext_db and remarque == "EXT":
                target_codes = [c for c in active_codes if c not in PRVT_MASTERS]
            else:
                target_codes = active_codes

            for code in target_codes:
                cursor.execute("""
                    SELECT AutoriseVte FROM AffectArtDetail
                    WHERE AffectArtMaster = ? AND Article = ?
                """, (code, article))
                row = cursor.fetchone()

                if row:
                    if row[0] == 0:
                        cursor.execute("""
                            UPDATE AffectArtDetail
                            SET AutoriseVte = 1
                            WHERE AffectArtMaster = ? AND Article = ?
                        """, (code, article))
                        logging.info(f"✏️ AutoriseVte=1 | {article} | {code}")
                else:
                    cursor.execute("""
                        INSERT INTO AffectArtDetail
                        (AffectArtMaster, Article, AutoriseVte, AutoriseRetour)
                        VALUES (?, ?, 1, 0)
                    """, (code, article))
                    logging.info(f"➕ INSERT | {article} | {code}")

                codes_processed.add(code)

        conn.commit()
        logging.info(f"✅ handle_article completed | Masters={len(codes_processed)}")
        return list(codes_processed)

    except Exception as e:
        conn.rollback()
        logging.error(f"❌ handle_article failed | Error={e}")
        raise

    finally:
        if cursor:
            cursor.close()


# ===========================
# 🧭 Post Processing Queries
# ===========================
def run_queries_for_channel(conn, codes_to_update):
    """Run post-processing queries for each AffectArtMaster code"""
    try:
        cursor = conn.cursor()
        for code in codes_to_update:
            delete_articles = f"""
                DELETE affectationarticles
                WHERE article NOT IN (
                    SELECT article FROM affectartdetail WHERE affectartmaster = '{code}'
                ) 
                AND vendeur IN (
                    SELECT code FROM vendeurs WHERE affectartMaster = '{code}' AND active = 1
                )
            """

            insert_active = f"""
                INSERT INTO affectationarticles (Article, Vendeur, AutoriseVte)
                SELECT afd.article, v.code, 1
                FROM affectartdetail afd
                INNER JOIN vendeurs v ON v.affectartMaster = '{code}' AND v.active = 1
                LEFT JOIN affectationarticles aa ON aa.Article = afd.article AND aa.Vendeur = v.code
                WHERE afd.affectartMaster = '{code}' AND afd.autorisevte = 1
                AND aa.Article IS NULL
            """

            insert_inactive = f"""
                INSERT INTO affectationarticles (Article, Vendeur, AutoriseVte)
                SELECT afd.article, v.code, 0
                FROM affectartdetail afd
                INNER JOIN vendeurs v ON v.affectartMaster = '{code}' AND v.active = 1
                LEFT JOIN affectationarticles aa ON aa.Article = afd.article AND aa.Vendeur = v.code
                WHERE afd.affectartMaster = '{code}' AND afd.autorisevte = 0
                AND aa.Article IS NULL
            """

            update_active = f"""
                UPDATE affectationarticles
                SET autorisevte = 1
                WHERE article IN (
                    SELECT article FROM affectartdetail WHERE autorisevte = 1 AND affectartMaster = '{code}'
                )
                AND vendeur IN (
                    SELECT code FROM vendeurs WHERE affectartMaster = '{code}' AND active = 1
                )
            """

            update_inactive = f"""
                UPDATE affectationarticles
                SET autorisevte = 0
                WHERE article IN (
                    SELECT article FROM affectartdetail WHERE autorisevte = 0 AND affectartMaster = '{code}'
                )
                AND vendeur IN (
                    SELECT code FROM vendeurs WHERE affectartMaster = '{code}' AND active = 1 AND ModeTournée = 2
                )
            """

            delete_prevendeur = f"""
                DELETE FROM affectationarticles
                WHERE article IN (
                    SELECT article FROM affectartdetail 
                    WHERE (autorisevte = 0 OR article IS NULL) AND affectartMaster = '{code}'
                )
                AND vendeur IN (
                    SELECT code FROM vendeurs 
                    WHERE affectartMaster = '{code}' AND active = 1 AND ModeTournée = 1
                )
            """

            cursor.execute(delete_articles)
            cursor.execute(insert_active)
            cursor.execute(insert_inactive)
            cursor.execute(update_active)
            cursor.execute(update_inactive)
            cursor.execute(delete_prevendeur)

            logging.info(f"✅ Post-processing queries executed for code: {code}")

        conn.commit()
        logging.info("✅ All queries executed successfully for this channel.")

    except Exception as e:
        logging.error(f"❌ Failed to execute post-processing queries: {e}")
    finally:
        cursor.close()

# ===========================
# 🏁 Main Function
# ===========================
def main():
    logging.info("🚀 Script started")

    try:
        excel_path = r""
        server = ""

        print(excel_path)
        logging.info(f"📂 Reading Excel file: {excel_path}")

        df = pd.read_excel(excel_path)

        # ===========================
        # 🧹 Validation & Cleaning
        # ===========================
        required_columns = {"Channel", "Article", "Remarque"}
        if not required_columns.issubset(df.columns):
            msg = f"❌ Excel file must contain columns: {required_columns}"
            print(msg)
            logging.error(msg)
            return

        df = df.dropna(subset=["Channel", "Article"])
        df["Channel"] = df["Channel"].astype(str).str.strip().str.upper()
        df["Article"] = df["Article"].astype(str).str.strip()
        df["Remarque"] = (
            df["Remarque"]
            .fillna("ALL")
            .astype(str)
            .str.strip()
            .str.upper()
        )

        logging.info(f"📊 Rows after cleaning: {len(df)}")

        # ===========================
        # 🔄 Processing by Channel
        # ===========================
        for channel in df["Channel"].unique():

            if channel not in channel_mapping:
                logging.warning(f"⚠️ Unknown channel '{channel}', skipped")
                continue

            db_name = channel_mapping[channel]
            channel_df = df[df["Channel"] == channel]

            # (Article, Remarque)
            articles_with_remarque = list(
                zip(channel_df["Article"], channel_df["Remarque"])
            )

            logging.info(
                f"🔄 Channel={channel} | DB={db_name} | Articles={len(articles_with_remarque)}"
            )

            print(f"🔌 Connecting to {channel} ({db_name})")
            conn = connect_to_database(server, db_name)

            if not conn:
                logging.error(f"❌ Connection failed for channel: {channel}")
                continue

            try:
                codes_processed = handle_article(
                    conn,
                    articles_with_remarque,
                    channel
                )

                if codes_processed:
                    run_queries_for_channel(conn, codes_processed)
                else:
                    logging.warning(
                        f"⚠️ No AffectArtMaster processed for channel: {channel}"
                    )

                logging.info(f"🔒 Finished processing channel: {channel}")

            except Exception as e:
                logging.error(
                    f"❌ Error while processing channel {channel}: {e}"
                )
                conn.rollback()

            finally:
                conn.close()

        logging.info("✅ Script finished successfully")

    except Exception as e:
        logging.critical(f"🔥 Unexpected fatal error: {e}")


# ===========================
# 🚀 Run
# ===========================
if __name__ == "__main__":
    main()
