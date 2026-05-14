import streamlit as st
import FinanceDataReader as fdr
import pandas as pd
import plotly.graph_objects as go
from datetime import datetime, timedelta
import time

# -----------------------------------------------------------------------------
# 1. 핵심 매매 알고리즘 클래스
# -----------------------------------------------------------------------------
class SwingStrategy:
    def __init__(self, ticker, start_date, end_date):
        self.ticker = ticker
        self.start_date = start_date
        self.end_date = end_date
        self.df = None

    def fetch_data(self):
        try:
            fetch_start = pd.to_datetime(self.start_date) - timedelta(days=30)
            self.df = fdr.DataReader(self.ticker, fetch_start, self.end_date)
            if self.df.empty: return False
            return True
        except:
            return False

    def calculate_signals(self):
        df = self.df.copy()
        
        # 1. 20일 평균 거래량 계산
        df['Vol_MA20'] = df['Volume'].rolling(window=20).mean()
        
        # 2. 기준봉 조건 (종가가 시가 대비 15% 이상 상승 & 거래량이 20일 평균의 500% 이상)
        cond_price = df['Close'] >= df['Open'] * 1.15
        cond_vol = df['Volume'] >= df['Vol_MA20'] * 5.0
        df['Is_Master'] = cond_price & cond_vol
        
        # 3. 기준선 계산 및 10일간 유지
        df['Master_High'] = df['High'].where(df['Is_Master']).ffill(limit=10)
        df['Master_Low'] = df['Low'].where(df['Is_Master']).ffill(limit=10)
        df['Master_Center'] = (df['Master_High'] + df['Master_Low']) / 2
        df['Master_Vol'] = df['Volume'].where(df['Is_Master']).ffill(limit=10)
        
        # 4. 진입 타점 계산
        is_not_master_day = ~df['Is_Master']
        has_active_master = df['Master_Center'].notna()
        
        cond_pullback = (
            (abs(df['Low'] - df['Master_Center']) / df['Master_Center'] <= 0.02) |
            (abs(df['Close'] - df['Master_Center']) / df['Master_Center'] <= 0.02)
        )
        cond_vol_drop = df['Volume'] <= (df['Master_Vol'] * 0.25)
        
        df['Buy_Signal'] = is_not_master_day & has_active_master & cond_pullback & cond_vol_drop
        
        self.df = df[df.index >= pd.to_datetime(self.start_date)]
        return self.df

# -----------------------------------------------------------------------------
# 2. 자동 스크리닝 함수
# -----------------------------------------------------------------------------
@st.cache_data(ttl=3600) # KRX 목록은 1시간 동안 캐싱하여 속도 향상
def get_krx_universe(top_n=200):
    """한국 거래소 종목 중 시가총액 상위 N개 종목을 가져옵니다."""
    krx = fdr.StockListing('KRX')
    # 우선주, 스팩주 등 제외 (간단한 필터링)
    krx = krx[~krx['Name'].str.contains('우|스팩|제[0-9]+호')]
    return krx.head(top_n)

# -----------------------------------------------------------------------------
# 3. Streamlit UI 구성
# -----------------------------------------------------------------------------
st.set_page_config(page_title="기준봉 눌림목 검색기", layout="wide")

st.title("🤖 마스터의 AI 스윙매매 추천 어플")
st.markdown("단일 종목을 분석하거나, 시장 전체를 스캔하여 오늘 매수 타점이 온 종목을 찾아냅니다.")

# 사이드바 모드 선택
mode = st.sidebar.radio("작업 모드 선택", ["🔍 단일 종목 분석", "🚀 전체 시장 자동 스캔"])

st.sidebar.markdown("---")
start_date = st.sidebar.date_input("기준 시작일", datetime.today() - timedelta(days=90))
end_date = st.sidebar.date_input("종료일(오늘)", datetime.today())

# ==========================================
# 모드 1: 단일 종목 분석 (이전과 동일하지만 간략화)
# ==========================================
if mode == "🔍 단일 종목 분석":
    ticker = st.sidebar.text_input("종목 코드 (Ticker)", value="005930")
    if st.sidebar.button("차트 분석 실행", type="primary"):
        with st.spinner('차트를 분석 중입니다...'):
            strategy = SwingStrategy(ticker, start_date, end_date)
            if strategy.fetch_data():
                result_df = strategy.calculate_signals()
                
                # Plotly 차트 그리기
                fig = go.Figure()
                fig.add_trace(go.Candlestick(
                    x=result_df.index, open=result_df['Open'], high=result_df['High'],
                    low=result_df['Low'], close=result_df['Close'], name='Candlestick',
                    increasing_line_color='red', decreasing_line_color='blue'
                ))
                fig.add_trace(go.Scatter(x=result_df.index, y=result_df['Master_Center'], mode='lines', line=dict(color='rgba(255, 165, 0, 0.8)', width=3), name='기준봉 중심선'))
                
                buy_signals = result_df[result_df['Buy_Signal']]
                if not buy_signals.empty:
                    fig.add_trace(go.Scatter(
                        x=buy_signals.index, y=buy_signals['Low'] * 0.95, mode='markers',
                        marker=dict(symbol='triangle-up', size=15, color='magenta', line=dict(width=2)), name='매수 신호'
                    ))

                fig.update_layout(title=f"{ticker} 차트 분석", height=600, template='plotly_white', xaxis_rangeslider_visible=False)
                st.plotly_chart(fig, use_container_width=True)

# ==========================================
# 모드 2: 전체 시장 자동 스캔 (마스터가 원하셨던 기능!)
# ==========================================
elif mode == "🚀 전체 시장 자동 스캔":
    scan_limit = st.sidebar.slider("검색 대상 (시가총액 상위 N개)", min_value=50, max_value=1000, value=200, step=50)
    st.info(f"💡 현재 코스피/코스닥 시가총액 상위 {scan_limit}개 종목을 대상으로 10일 이내에 기준봉이 발생하고, **'최근 3일 이내에 매수 타점이 온 종목'**을 자동으로 찾아냅니다.")
    
    if st.sidebar.button("AI 자동 추천 시작", type="primary"):
        universe = get_krx_universe(top_n=scan_limit)
        
        # UI 업데이트용 요소
        progress_bar = st.progress(0)
        status_text = st.empty()
        
        recommended_stocks = []
        total_stocks = len(universe)
        
        start_time = time.time()
        
        for i, (idx, row) in enumerate(universe.iterrows()):
            code = row['Code']
            name = row['Name']
            
            # 진행 상태 업데이트
            status_text.text(f"스캔 중... [{i+1}/{total_stocks}] : {name} ({code})")
            progress_bar.progress((i + 1) / total_stocks)
            
            # 전략 실행
            strategy = SwingStrategy(code, start_date, end_date)
            if strategy.fetch_data():
                result_df = strategy.calculate_signals()
                if not result_df.empty:
                    # '최근 3거래일' 안에 매수 신호가 발생한 종목만 필터링
                    recent_signals = result_df.iloc[-3:]
                    if recent_signals['Buy_Signal'].any():
                        # 신호가 발생한 날짜 중 가장 최근 날짜 가져오기
                        signal_date = recent_signals[recent_signals['Buy_Signal']].index[-1].strftime('%Y-%m-%d')
                        target_price = recent_signals['Master_Center'].iloc[-1]
                        
                        recommended_stocks.append({
                            "종목명": name,
                            "종목코드": code,
                            "타점 발생일": signal_date,
                            "추천 매수가 (중심선)": f"{int(target_price):,}원",
                            "현재가": f"{int(result_df['Close'].iloc[-1]):,}원"
                        })
        
        end_time = time.time()
        status_text.success(f"✅ 스캔 완료! (소요 시간: {round(end_time - start_time, 1)}초)")
        progress_bar.empty()
        
        # 결과 출력
        st.subheader(f"🎯 AI 추천 스윙 타점 종목 (총 {len(recommended_stocks)}건)")
        
        if recommended_stocks:
            res_df = pd.DataFrame(recommended_stocks)
            st.dataframe(res_df, use_container_width=True)
            st.markdown("👉 **팁:** 위 표에서 추천된 종목 코드를 복사하여 좌측의 **[🔍 단일 종목 분석]** 모드에 넣으시면 차트를 바로 확인하실 수 있습니다!")
        else:
            st.warning("현재 시장 상황에서 설정하신 기준봉/눌림목 조건을 만족하는 종목이 없습니다. 시장에 주도주가 없거나 폭락장일 수 있습니다.")