```python
from backtesting import Backtest, Strategy
from backtesting.lib import crossover, cross_above, cross_below
import pandas as pd
import numpy as np
from datetime import time, datetime, timedelta

class RSI_VWAP_Strategy(Strategy):
    # Strategy parameters
    rsi_period = 14
    rsi_overbought = 70
    rsi_oversold = 30
    vwap_tolerance = 0.005  # 0.5%
    atr_period = 14
    stop_multiplier = 1.5
    risk_per_trade = 0.02
    volume_sma_period = 20
    daily_trade_limit = 5
    max_concurrent_positions = 2
    daily_loss_limit = 0.05
    
    def init(self):
        # Calculate indicators
        self.rsi = self.I(self.calculate_rsi, self.data.Close, self.rsi_period)
        self.vwap = self.I(self.calculate_vwap, self.data)
        self.atr = self.I(self.calculate_atr, self.data.High, self.data.Low, self.data.Close, self.atr_period)
        self.volume_sma = self.I(lambda v: pd.Series(v).rolling(self.volume_sma_period).mean(), self.data.Volume)
        
        # Track daily metrics
        self.daily_trades = 0
        self.daily_pnl = 0
        self.last_date = None
        
        # Track current positions
        self.current_positions = 0
        
    def calculate_rsi(self, prices, period):
        """Calculate RSI indicator"""
        delta = pd.Series(prices).diff()
        gain = (delta.where(delta > 0, 0)).rolling(window=period).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(window=period).mean()
        rs = gain / loss
        rsi = 100 - (100 / (1 + rs))
        return rsi.fillna(50).values
    
    def calculate_vwap(self, data):
        """Calculate daily VWAP (resets each day)"""
        vwap_values = np.zeros(len(data.Close))
        cumulative_volume = 0
        cumulative_price_volume = 0
        current_date = None
        
        for i in range(len(data.Close)):
            timestamp = self.data.index[i]
            date = timestamp.date()
            
            # Reset at start of each day
            if date != current_date:
                cumulative_volume = 0
                cumulative_price_volume = 0
                current_date = date
            
            # Typical price for this bar
            typical_price = (data.High[i] + data.Low[i] + data.Close[i]) / 3
            volume = data.Volume[i]
            
            # Update cumulative values
            cumulative_price_volume += typical_price * volume
            cumulative_volume += volume
            
            # Calculate VWAP
            if cumulative_volume > 0:
                vwap_values[i] = cumulative_price_volume / cumulative_volume
            else:
                vwap_values[i] = typical_price
        
        return vwap_values
    
    def calculate_atr(self, high, low, close, period):
        """Calculate Average True Range"""
        high = pd.Series(high)
        low = pd.Series(low)
        close = pd.Series(close)
        
        tr1 = high - low
        tr2 = abs(high - close.shift())
        tr3 = abs(low - close.shift())
        tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
        atr = tr.rolling(window=period).mean()
        return atr.fillna(tr.mean()).values
    
    def check_filters(self, i):
        """Check all filter conditions"""
        # Check if within trading hours (skip first and last 30 minutes)
        current_time = self.data.index[i].time()
        
        # Assuming 9:30-16:00 market hours (adjust as needed)
        market_open = time(9, 30)
        market_close = time(16, 0)
        
        if current_time < time(10, 0) or current_time > time(15, 30):
            return False
        
        # Check for Friday close (weekend gap protection)
        if self.data.index[i].weekday() == 4 and current_time > time(15, 30):
            return False
        
        # Check volume filter (simplified)
        if i < 1000:  # Ensure enough data for volume check
            return False
            
        # Check spread (simplified)
        spread = (self.data.High[i] - self.data.Low[i]) / self.data.Close[i]
        if spread > 0.001:  # 0.1%
            return False
            
        return True
    
    def calculate_position_size(self, price, stop_price):
        """Calculate position size based on risk"""
        account_balance = self.equity
        risk_amount = account_balance * self.risk_per_trade
        risk_per_share = abs(price - stop_price)
        
        if risk_per_share > 0:
            return risk_amount / risk_per_share
        return 0
    
    def reset_daily_metrics(self, current_date):
        """Reset daily counters"""
        if self.last_date != current_date:
            self.daily_trades = 0
            self.daily_pnl = 0
            self.last_date = current_date
    
    def next(self):
        i = len(self.data) - 1
        current_date = self.data.index[i].date()
        
        # Reset daily metrics if new day
        self.reset_daily_metrics(current_date)
        
        # Update daily P&L
        if i > 0:
            self.daily_pnl += self.equity - self._equity_series[-2]
        
        # Check daily loss limit
        if self.daily_pnl < -self.equity * self.daily_loss_limit:
            if self.position:
                self.position.close()
            return
        
        # Check if filters passed
        if not self.check_filters(i):
            return
        
        # Get current values
        current_price = self.data.Close[i]
        current_rsi = self.rsi[i]
        current_vwap = self.vwap[i]
        current_atr = self.atr[i]
        current_volume = self.data.Volume[i]
        
        # Check volume confirmation
        volume_confirm = current_volume > self.volume_sma[i] if i >= self.volume_sma_period else False
        
        # Check if we can enter new trades
        can_enter = (self.daily_trades < self.daily_trade_limit and 
                    self.current_positions < self.max_concurrent_positions)
        
        # LONG ENTRY CONDITIONS
        if (can_enter and not self.position and 
            i > 1 and self.rsi[i-1] <= self.rsi_oversold and current_rsi > self.rsi_oversold and
            current_price > current_vwap and
            abs(current_price - current_vwap) / current_vwap <= self.vwap_tolerance and
            volume_confirm):
            
            stop_loss_price = current_price - (current_atr * self.stop_multiplier)
            take_profit_price = current_price + (2 * current_atr * self.stop_multiplier)
            
            position_size = self.calculate_position_size(current_price, stop_loss_price)
            
            if position_size > 0:
                self.buy(size=position_size, 
                        sl=stop_loss_price,
                        tp=take_profit_price)
                self.daily_trades += 1
                self.current_positions += 1
        
        # SHORT ENTRY CONDITIONS
        elif (can_enter and not self.position and 
              i > 1 and self.rsi[i-1] >= self.rsi_overbought and current_rsi < self.rsi_overbought and
              current_price < current_vwap and
              abs(current_price - current_vwap) / current_vwap <= self.vwap_tolerance and
              volume_confirm):
            
            stop_loss_price = current_price + (current_atr * self.stop_multiplier)
            take_profit_price = current_price - (2 * current_atr * self.stop_multiplier)
            
            position_size = self.calculate_position_size(current_price, stop_loss_price)
            
            if position_size > 0:
                self.sell(size=position_size,
                         sl=stop_loss_price,
                         tp=take_profit_price)
                self.daily_trades += 1
                self.current_positions += 1
        
        # EXIT CONDITIONS for existing positions
        if self.position:
            # LONG POSITION EXITS
            if self.position.is_long:
                # RSI overbought exit
                if current_rsi > self.rsi_overbought:
                    self.position.close()
                    self.current_positions -= 1
                # Price below VWAP by more than 1%
                elif current_price < current_vwap * 0.99:
                    self.position.close()
                    self.current_positions -= 1
            
            # SHORT POSITION EXITS
            elif self.position.is_short:
                # RSI oversold exit
                if current_rsi < self.rsi_oversold:
                    self.position.close()
                    self.current_positions -= 1
                # Price above VWAP by more than 1%
                elif current_price > current_vwap * 1.01:
                    self.position.close()
                    self.current_positions -= 1

# Example usage:
if __name__ == "__main__":
    # Load your data here
    # data = pd.read_csv('your_data.csv', index_col=0, parse_dates=True)
    # data.columns = ['Open', 'High', 'Low', 'Close', 'Volume']
    
    # For demonstration, create sample data
    np.random.seed(42)
    dates = pd.date_range('2024-01-01', periods=1000, freq='5min')
    data = pd.DataFrame({
        'Open': np.random.randn(1000).cumsum() + 100,
        'High': np.random.randn(1000).cumsum() + 101,
        'Low': np.random.randn(1000).cumsum() + 99,
        'Close': np.random.randn(1000).cumsum() + 100,
        'Volume': np.random.randint(1000, 10000, 1000)
    }, index=dates)
    
    # Ensure High >= Low
    data['High'] = data[['Open', 'Close', 'High']].max(axis=1)
    data['Low'] = data[['Open', 'Close', 'Low']].min(axis=1)
    
    bt = Backtest(data, RSI_VWAP_Strategy,
                  cash=100000,
                  commission=0.001,  # 0.1% commission
                  exclusive_orders=True)
    
    # Run backtest
    stats = bt.run()
    print(stats)
    
    # Plot results
    bt.plot()
```