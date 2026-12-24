package com.docplatform.backend.repository;

import com.docplatform.backend.entity.Document;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Modifying;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;
import org.springframework.stereotype.Repository;
import org.springframework.transaction.annotation.Transactional;

import java.time.Instant;
import java.util.List;
import java.util.Optional;

@Repository
public interface DocumentRepository extends JpaRepository<Document, Long> {

    Optional<Document> findByContentHash(String contentHash);

    @Query("select d.id from Document d where d.status = :status "
            + "and (d.updatedAt is null or d.updatedAt < :cutoff)")
    List<Long> findStaleIds(@Param("status") String status, @Param("cutoff") Instant cutoff);

    // Conditional, so only one caller wins and publishes when several race
    @Transactional
    @Modifying(clearAutomatically = true)
    @Query("update Document d set d.updatedAt = :now where d.id = :id and d.status = :status "
            + "and (d.updatedAt is null or d.updatedAt < :cutoff)")
    int touchIfStale(@Param("id") Long id, @Param("status") String status,
                     @Param("cutoff") Instant cutoff, @Param("now") Instant now);

    // Conditional, so only one caller wins and publishes when several race
    @Transactional
    @Modifying(clearAutomatically = true)
    @Query("update Document d set d.status = 'PENDING', d.updatedAt = :now, "
            + "d.attempts = 0, d.lastError = null "
            + "where d.id = :id and d.status = 'FAILED'")
    int requeueIfFailed(@Param("id") Long id, @Param("now") Instant now);
}
