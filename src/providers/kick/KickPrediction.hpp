// SPDX-FileCopyrightText: 2026 Contributors to Chatterino <https://chatterino.com>
//
// SPDX-License-Identifier: MIT

#pragma once

#include <magic_enum/magic_enum.hpp>
#include <QDateTime>
#include <QString>

#include <chrono>
#include <cstdint>
#include <optional>
#include <vector>

namespace chatterino {

class BoostJsonObject;

struct KickPredictionOutcome {
    QString id;
    QString title;
    /// Points contributed by all users.
    uint64_t totalVoteAmount = 0;
    /// Number of voters, not points.
    uint64_t voteCount = 0;
    /// Payout multiplier, e.g. 1.75 returns 1.75x a winning stake. Zero while
    /// there are no votes.
    double returnRate = 0.0;

    auto operator<=>(const KickPredictionOutcome &other) const = default;
};

/// Full prediction state.
struct KickPrediction {
    enum class State : uint8_t {
        Active,
        Locked,
        Resolved,
        Cancelled,
        Unknown,
    };

    QString id;
    QString title;
    State state = State::Unknown;
    std::vector<KickPredictionOutcome> outcomes;
    /// How long voting stays open, measured from `createdAt`.
    std::chrono::seconds duration{0};
    QDateTime createdAt;
    QDateTime updatedAt;
    QDateTime lockedAt;
    QString winningOutcomeID;

    static std::optional<KickPrediction> parse(BoostJsonObject prediction);

    /// Invalid if `createdAt` or `duration` is missing.
    QDateTime votingEndsAt() const;
    /// When the prediction stops being shown. Invalid if it never does.
    QDateTime expiresAt() const;

    uint64_t totalVoteAmount() const;
    bool isFinished() const;
    const KickPredictionOutcome *winningOutcome() const;

    auto operator<=>(const KickPrediction &other) const = default;
};

}  // namespace chatterino

template <>
constexpr magic_enum::customize::customize_t
    magic_enum::customize::enum_name<chatterino::KickPrediction::State>(
        chatterino::KickPrediction::State value) noexcept
{
    using chatterino::KickPrediction;
    switch (value)
    {
        case KickPrediction::State::Active:
            return "ACTIVE";
        case KickPrediction::State::Locked:
            return "LOCKED";
        case KickPrediction::State::Resolved:
            return "RESOLVED";
        case KickPrediction::State::Cancelled:
            return "CANCELLED";

        default:
            return default_tag;
    }
}
