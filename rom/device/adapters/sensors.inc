    using avm::Channel;
    Channel channel;
    switch (mSensorInfo.type) {
        case SensorType::ACCELEROMETER: channel = Channel::Accel; break;
        case SensorType::GYROSCOPE: channel = Channel::Gyro; break;
        case SensorType::MAGNETIC_FIELD: channel = Channel::Magnetic; break;
        case SensorType::LIGHT: channel = Channel::Light; break;
        case SensorType::PROXIMITY: channel = Channel::Proximity; break;
        default: return {};
    }
    auto sample = avm::latest(channel);
    if (!sample || sample->elapsed_ns <= mAvmLastEvent) return {};
    const auto& v = sample->values;
    Event event{};
    event.sensorHandle = mSensorInfo.sensorHandle;
    event.sensorType = mSensorInfo.type;
    event.timestamp = sample->elapsed_ns;
    if (channel == Channel::Light || channel == Channel::Proximity) {
        event.payload.set<EventPayload::Tag::scalar>(static_cast<float>(v[0]));
    } else {
        EventPayload::Vec3 vec{};
        vec.x = v[0];
        vec.y = v[1];
        vec.z = v[2];
        vec.status = SensorStatus::ACCURACY_MEDIUM;
        event.payload.set<EventPayload::Tag::vec3>(vec);
    }
    mAvmLastEvent = event.timestamp;
    return {event};
