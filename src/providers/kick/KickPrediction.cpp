// SPDX-FileCopyrightText: 2026 Contributors to Chatterino <https://chatterino.com>
//
// SPDX-License-Identifier: MIT

#include "providers/kick/KickPrediction.hpp"

#include "util/BoostJsonWrap.hpp"

#include <numeric>

namespace {

using namespace std::chrono_literals;

constexpr auto FINISHED_LINGER = 30s;
constexpr std::chrono::seconds LOCKED_LINGER = 15min;

}  // namespace

namespace chatterino {

std::optional<KickPrediction> KickPrediction::parse(BoostJsonObject prediction)
{
    auto id = prediction["id"].toQString();
    if (id.isEmpty())
    {
        return std::nullopt;
    }

    KickPrediction pred{
        .id = std::move(id),
        .title = prediction["title"].toQString(),
        .state =
            magic_enum::enum_cast<State>(prediction["state"].toStringView())
                .value_or(State::Unknown),
        .duration = std::chrono::seconds{prediction["duration"].toInt64()},
        .createdAt = QDateTime::fromString(prediction["created_at"].toQString(),
                                           Qt::ISODateWithMs),
        .updatedAt = QDateTime::fromString(prediction["updated_at"].toQString(),
                                           Qt::ISODateWithMs),
        .lockedAt = QDateTime::fromString(prediction["locked_at"].toQString(),
                                          Qt::ISODateWithMs),
        .winningOutcomeID = prediction["winning_outcome_id"].toQString(),
    };

    for (auto outcomeValue : prediction["outcomes"].toArray())
    {
        auto outcome = outcomeValue.toObject();
        pred.outcomes.push_back({
            .id = outcome["id"].toQString(),
            .title = outcome["title"].toQString(),
            .totalVoteAmount = outcome["total_vote_amount"].toUint64(),
            .voteCount = outcome["vote_count"].toUint64(),
            .returnRate = outcome["return_rate"].toDouble(),
        });
    }
    if (pred.outcomes.empty())
    {
        return std::nullopt;
    }

    return pred;
}

QDateTime KickPrediction::votingEndsAt() const
{
    if (!this->createdAt.isValid() || this->duration.count() <= 0)
    {
        return {};
    }
    return this->createdAt.addSecs(this->duration.count());
}

QDateTime KickPrediction::expiresAt() const
{
    switch (this->state)
    {
        case State::Active: {
            auto endsAt = this->votingEndsAt();
            if (!endsAt.isValid())
            {
                return {};
            }
            return endsAt.addSecs(LOCKED_LINGER.count());
        }
        case State::Locked: {
            auto since =
                this->lockedAt.isValid() ? this->lockedAt : this->updatedAt;
            if (!since.isValid())
            {
                return {};
            }
            return since.addSecs(LOCKED_LINGER.count());
        }
        case State::Resolved:
        case State::Cancelled:
            if (!this->updatedAt.isValid())
            {
                return {};
            }
            return this->updatedAt.addSecs(FINISHED_LINGER.count());
        case State::Unknown:
            return {};
    }
    return {};
}

uint64_t KickPrediction::totalVoteAmount() const
{
    return std::accumulate(this->outcomes.begin(), this->outcomes.end(),
                           uint64_t{0}, [](uint64_t acc, const auto &outcome) {
                               return acc + outcome.totalVoteAmount;
                           });
}

bool KickPrediction::isFinished() const
{
    return this->state == State::Resolved || this->state == State::Cancelled;
}

const KickPredictionOutcome *KickPrediction::winningOutcome() const
{
    if (this->winningOutcomeID.isEmpty())
    {
        return nullptr;
    }
    for (const auto &outcome : this->outcomes)
    {
        if (outcome.id == this->winningOutcomeID)
        {
            return &outcome;
        }
    }
    return nullptr;
}

}  // namespace chatterino
