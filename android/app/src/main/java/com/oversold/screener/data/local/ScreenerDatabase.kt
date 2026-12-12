package com.oversold.screener.data.local

import android.content.Context
import androidx.room.Database
import androidx.room.Room
import androidx.room.RoomDatabase

@Database(
    entities = [
        TradingDayEntity::class,
        ScreenedStockEntity::class,
        SyncedMonthEntity::class,
    ],
    version = 1,
    exportSchema = false,
)
abstract class ScreenerDatabase : RoomDatabase() {
    abstract fun screenerDao(): ScreenerDao

    companion object {
        @Volatile
        private var instance: ScreenerDatabase? = null

        fun getInstance(context: Context): ScreenerDatabase {
            return instance ?: synchronized(this) {
                instance ?: Room.databaseBuilder(
                    context.applicationContext,
                    ScreenerDatabase::class.java,
                    "oversold_screener.db",
                ).build().also { instance = it }
            }
        }
    }
}
