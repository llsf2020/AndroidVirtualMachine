        int64_t last = -1;
        do {
            auto fix = avm::latest(avm::Channel::Location);
            if (!mIsActive) break;
            if (!fix || fix->elapsed_ns <= last) continue;
            const auto age = ::android::elapsedRealtimeNano() - fix->elapsed_ns;
            if (age < 0 || age > 30000000000LL) continue;
            GnssLocation location{};
            location.gnssLocationFlags = GnssLocation::HAS_LAT_LONG | GnssLocation::HAS_HORIZONTAL_ACCURACY;
            location.latitudeDegrees = fix->values[0];
            location.longitudeDegrees = fix->values[1];
            location.horizontalAccuracyMeters = fix->values[2];
            location.elapsedRealtime.flags = ElapsedRealtime::HAS_TIMESTAMP_NS;
            location.elapsedRealtime.timestampNs = fix->elapsed_ns;
            location.timestampMillis = std::chrono::duration_cast<std::chrono::milliseconds>(
                    std::chrono::system_clock::now().time_since_epoch()).count() - age / 1000000;
            last = fix->elapsed_ns;
            mFirstFixReceived = true;
            reportLocation(location);
        } while (mIsActive && mThreadBlocker.wait_for(std::chrono::milliseconds(mMinIntervalMs)));
