package org.androidvirtualmachine.di

import android.content.Context
import androidx.room.Room
import dagger.Module
import dagger.Provides
import dagger.hilt.InstallIn
import dagger.hilt.android.qualifiers.ApplicationContext
import dagger.hilt.components.SingletonComponent
import javax.inject.Singleton
import org.androidvirtualmachine.data.repository.VMInstanceDao
import org.androidvirtualmachine.data.repository.VineDatabase

@Module
@InstallIn(SingletonComponent::class)
object DatabaseModule {
    @Provides
    @Singleton
    fun provideDatabase(@ApplicationContext context: Context): VineDatabase =
        Room.databaseBuilder(context, VineDatabase::class.java, VineDatabase.DATABASE_NAME)
            .addMigrations(VineDatabase.MIGRATION_1_3, VineDatabase.MIGRATION_2_3)
            .fallbackToDestructiveMigration(dropAllTables = true)
            .build()

    @Provides
    fun provideVMInstanceDao(db: VineDatabase): VMInstanceDao = db.vmInstanceDao()
}
